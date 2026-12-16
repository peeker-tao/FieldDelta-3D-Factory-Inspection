from pathlib import Path

s = Path("template.htm").read_text(encoding="utf8")
assert s.count("PAYLOAD") == 1
Path("FieldDelta.html").write_text(
    s.replace("PAYLOAD", Path("data.js").read_text()), encoding="utf8"
)
