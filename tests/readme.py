"""The README shows the answer that tests/live.sh gets, and names every option and every word of an answer."""
from pathlib import Path
import re
import subprocess
import sys

TOP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOP))
from rarchlib.answer import WORDS
from rarchlib.command import VERSION

readme = (TOP / "README.md").read_text()
answer = (TOP / "tests/live.txt").read_text()
assert "$ ./rarch\n" + answer.splitlines()[0] in readme, "live.txt records the default preview"
assert re.sub(r"before-\d{4}-\d\d-\d\d-\d{6}", "before-DATE", readme).count(answer) == 1, "the example isn't tests/live.txt"
table = set(re.findall(r"^\| `(\w+)` \|", readme, re.M))
assert table == set(WORDS), (table, WORDS)
text = subprocess.run([sys.executable, TOP / "rarch", "--help"], text=True, capture_output=True, check=True).stdout
options = set(re.findall(r"--[a-z]+", text)) - {"--help", "--version"}
assert options <= set(re.findall(r"--[a-z]+", readme)), options
help_text = " ".join(text.split())
assert "rarch --strict FOLDER" in help_text and "rarch --strict FOLDER" in readme
for code in range(3):
    assert f"status {code}" in help_text.lower() and f"| {code} |" in readme
assert f'version = "{VERSION}"' in (TOP / "MODULE.bazel").read_text()
assert set(re.findall(r"rarch-(\d+\.\d+\.\d+)-linux", readme)) == {VERSION}
assert readme.isascii()
# The release includes the guides, but not the tests they cite.
for page in [TOP / "README.md", *(TOP / "docs").glob("*.md")]:
    for link in re.findall(r"\]\(([^)#]*tests/[^)#]+)", page.read_text()):
        prefix = f"https://github.com/BackendCat/rarch/blob/v{VERSION}/"
        assert link.startswith(prefix) and (TOP / link.removeprefix(prefix)).is_file(), (page, link)

print("README.md agrees")
