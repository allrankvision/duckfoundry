"""Attach the timed inbox to the archived host-only first-fill fixture."""

import subprocess
import tempfile
from pathlib import Path

from m2_fifo_veto import replace, source, tx


def generated():
    code = source(True).replace("edge->room<1>(nowUs,1130)", "room(nowUs)")
    assert code.count("room(nowUs)") == 2
    code = replace(code, "nowUs=first;", "nowUs=first; inject(0);")
    code = replace(
        code, "if(++attempts>256)", "if(!attempts) inject(1); if(++attempts>256)"
    )
    code = replace(
        code, "if (between &&", "if(fifo.size()==1) inject(2); if (between &&"
    )
    code = replace(
        code,
        "edge->observe<1>(nowUs).result!=Word::Before",
        "(joined && !inbox->check(nowUs)) || nowUs>=deadline",
    )
    return code


def with_goal(code):
    # The original stub discards the returned byte count. Require full peeks,
    # and keep the queue opaque so a wrapped frame need not be contiguous.
    code = replace(
        code,
        "static void ring_buf_peek(Ring* r,uint8_t* p,int n){ memcpy(p,r->data(),n); }",
        """static int ring_buf_peek(Ring* r,uint8_t* p,int n){
  int count=min(n,int(r->size()));
  memcpy(p,r->data(),count);
  return count;
}""",
    )
    code = replace(
        code,
        "ring_buf_peek(&tx.ringbuf, &buf[0], length);",
        """if(!m2tx::inspect(*goal,submitted,goalScratch,ring_buf_size_get(&tx.ringbuf),
            buf,length,[&](uint8_t* out,size_t n){return ring_buf_peek(&tx.ringbuf,out,n);})){
            reject(); break;
        }""",
    )
    code = '#include "m2_fifo_peek.h"\nstatic m2tx::Scratch goalScratch;\n' + code
    code = replace(code, "if(ret<=0 || ret>length)", "if(!goal->advance(ret,length))")
    return code


def run(sanitize=False, *, identity=False):
    case = "m2_fifo_identity.cpp" if identity else "m2_fifo_join.cpp"
    code = generated()
    return compile_case(case, with_goal(code) if identity else code, sanitize)


def compile_case(case, code, sanitize):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "generated.inc").write_text(code)
        exe = root / "join"
        flags = (
            ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            if sanitize
            else []
        )
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-pthread",
                "-O1",
                "-DM2_OFFLINE_REPLAY",
                *flags,
                "-I",
                root,
                "-I",
                tx.HERE,
                Path(__file__).with_name(case),
                "-o",
                exe,
            ],
            check=True,
        )
        return subprocess.check_output([exe], text=True, timeout=10)


if __name__ == "__main__":
    print(run(), end="")
