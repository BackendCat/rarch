"""Compare the Rattle executable with the local vercmp binary."""
from itertools import product
from subprocess import check_output
import sys

spellings = [
    "1", "1-1", "1-2", "1.-1", "1.1-1", "1..a-1", "1_1-1", "1...-1",
    "1a", "1.a", "1a1", "1a.0", "1a0", "1a.1", "1..", "1+001", "001.1",
    "0:1", "2:1", "20:0", "10", "2", "1-1.2", "1-1.10", "a", "a1", "A", ".",
    ".a", "+2", "1+0", "1.00", "1.0a", "1.0", "1.0.a", "1.0.1", "9" * 100, "@2", "!2", "=2",
]
pairs = list(product(spellings, repeat=2))
request = "".join(f"{a} {b}\n" for a, b in pairs)
answers = check_output([sys.argv[1]], input=request, text=True, timeout=30)
for (a, b), answer in zip(pairs, answers.splitlines(), strict=True):
    expected = int(check_output(["vercmp", a, b], timeout=2))
    if int(answer) != expected:
        raise AssertionError((a, b, answer, expected))
print(len(pairs), "ordered pairs agree with vercmp")
