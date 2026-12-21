"""Exercise the pinned yaw01 serial IRQ with a single, isolated goal buffer."""

import subprocess
import tempfile
from pathlib import Path

import m2_tx_review as tx


def replace(text, a, b):
    if text.count(a) != 1:
        raise ValueError("changed fixture")
    return text.replace(a, b)


def source(guard):
    irq = tx.sources()
    if guard:
        irq = replace(irq, "if (!update) {", "if (update!=1) { reject();")
        irq = replace(
            irq,
            "while (uart_irq_tx_ready(uart) && ((length = ring_buf_size_get(&tx.ringbuf)) > 0)) {",
            """while ((length = ring_buf_size_get(&tx.ringbuf)) > 0) {
        int ready=uart_irq_tx_ready(uart);
        if (!ready) break;
        if (ready<0 || rejected) { reject(); break; }""",
        )
        irq = replace(
            irq,
            "ret = uart_fifo_fill(uart, &buf[0], length);",
            """if (!started && (generation!=1 || tx.ringbuf.size()!=113 ||
            uart_irq_tx_complete(uart)!=1 || !edge->room<1>(nowUs,1130))) {
            reject(); break;
        }
        ret = uart_fifo_fill(uart, &buf[0], length);
        if(ret<=0 || ret>length){reject(); break;}
        started=true;""",
        )
        irq = replace(
            irq,
            "while (ring_buf_size_get(&tx.ringbuf) > 0) {",
            """while (ring_buf_size_get(&tx.ringbuf) > 0) {
        if(!started && !edge->room<1>(nowUs,1130))reject();
        if(rejected)throw Denied{};""",
        )
        irq = replace(
            irq,
            "Serial1.flush();++writes;",
            """Serial1.flush();
        if(edge->observe<1>(nowUs).result!=Word::Before) throw Late{};
        ++writes;""",
        )
    stub = (
        (tx.HERE / "m2_tx_fixture.cpp")
        .read_text()
        .split("static void delayedFill()")[0]
    )
    stub = replace(
        stub,
        "static int uart_irq_tx_ready(int) { return 1; }",
        "static int uart_irq_tx_ready(int) { return readyState; }",
    )
    stub = replace(
        stub,
        "  if (errorFill)",
        """  if(++attempts>256) throw Spin{};
  if (zeroFill || (partialFailure && fifo.size()==1)) return 0;
  if (partial) n=1;
  if (pauseInside && fifo.empty()) nowUs=deadline;
  if (errorFill)""",
    )
    stub = replace(
        stub,
        "  observation->filled(nowUs,n);",
        """  observation->filled(nowUs,n);
  if (between && fifo.size()==1) nowUs=deadline;""",
    )
    stub = replace(
        stub,
        "  if(allowIrq) dispatch();",
        """  if (yields==1) {
    nowUs=first;
    if (changeOwner) ++generation;
    if (withdraw) edge->stop();
  } else if(!allowIrq || !readyState) nowUs=deadline;
  if(allowIrq) dispatch();""",
    )
    return replace(stub, '#include "pinned_tx.inc"', irq)


def run(sanitize=False):
    results = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for guard in (False, True):
            (root / "generated.inc").write_text(source(guard))
            exe = root / "test"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-O1",
                    "-DM2_OFFLINE_REPLAY",
                    *(
                        ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
                        if sanitize
                        else []
                    ),
                    "-I",
                    root,
                    "-I",
                    tx.HERE,
                    Path(__file__).with_suffix(".cpp"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            results.append(subprocess.check_output([exe], text=True, timeout=10))
    return results


if __name__ == "__main__":
    for result in run():
        print(result, end="")
