"""Synthetic input for the private, threaded C3 owner. No hardware APIs."""
import struct

from m2_slot_reader import COMPACT_OFFSET, COMPACT_WIDTH, HEADER, CAPACITY

# Sources for writes 21..25. 21 is replaced before 3003, 24 before 5003.
FEEDBACK = ((3000, 110), (3002, 20110), (4998, 19980004), (5000, 20000004))

# Execute the same staged C3 ring and compact encoder in the binding subprocess.
CPP = r"""
 for(uint32_t t=2999;t<=5003;++t){
    const uint32_t start=(t-3000)*10000u+(t<=3063?70:0);
    auto send=[](unsigned seq,unsigned src,unsigned rx){
        slotWindow.write(seq,src,rx-10,rx,0,0);
    };
    if(t==3003){send(21,110,26000);send(22,20110,29000);}
    if(t==4999)send(23,19980004,19989800);
    if(t==5003){send(24,20000004,20029700);send(25,20020004,20029800);}
    const unsigned n=t==3003 || t==5003?2:t==4999?1:0;
    slotWindow.pick(t,start,start+(t<=3063?30:1),n,n!=0,
                    t==3003?22:t==4999?23:t==5003?25:0,
                    t==3003?20110:t==4999?19980004:t==5003?20020004:0,0,0,false);
 }
 slotWindow.pick(5004,0,0,0,false,0,0,0,0,true);
 for(unsigned i=0;i<m2slot::Header+m2slot::Capacity*m2compact::Width;i++){
    unsigned value=m2compact::read(slotWindow,i,m2boot::id,5003);
    assert(fwrite(&value,4,1,stdout)==1);
 }
"""


def receive(worker):
    n = HEADER+CAPACITY*COMPACT_WIDTH
    return struct.unpack(f"<{n}I", worker.stdout.read(n*4))


def append(board, words):
    b = board.bound
    # The first two writes trigger I1 early. Do not fabricate a later I1
    # window around the J2 refusal. The two rings have independent triggers.
    board.counters[2013+12] = 110
    board.counters[2013+20] = 20110
    ring = [0x4D324931, 40, 18, 16, 3003, 2, 3015, 5003]
    for i in range(16):
        start = 10000*i
        batch = [2, 22, 20110, 29000] if i == 3 else [0]*4
        prior = [22, 20110, 30110] if i > 3 else [0]*3
        ring.extend([3000+i, start+70, start+100, start+110, start+110, start+110,
                     start+110, *batch, *prior, 4+2*(i == 3)+(i > 3), 0, 0, 0])
    b[14:14+728] = ring+[0]*(728-len(ring))
    b.extend([0]*(COMPACT_OFFSET-3239-len(b)))
    b.extend(words)


def disturb(packets, reply, case):
    """Alter one of the two independent reads on the stopped stream."""
    pos, size = packets[-1]
    if case == "changed" and (pos, size) == (COMPACT_OFFSET, 40):
        return reply[:108] + bytes([reply[108] ^ 1]) + reply[109:]
    if case == "generation" and (pos, size) == (3239, 14) and packets[-2][0] >= COMPACT_OFFSET:
        return reply[:52] + bytes([reply[52] ^ 1]) + reply[53:]
    if case == "overflow" and pos == COMPACT_OFFSET:
        return reply[:88] + bytes([reply[88] | 1]) + reply[89:]
    return reply
