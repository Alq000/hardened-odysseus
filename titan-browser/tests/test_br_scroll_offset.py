"""view_offset(): br_scroll must return the text at the viewport, not the page top (BACKLOG 1.2)."""
import ast, re, pathlib
src = pathlib.Path(__file__).resolve().parent.parent / "files" / "br_server.py"
tree = ast.parse(src.read_text())
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "view_offset")
ns = {"re": re}; exec(compile(ast.Module([fn], []), str(src), "exec"), ns)
view_offset = ns["view_offset"]
text = "\n".join(f"Line {i:03d} some paragraph text here" for i in range(300))

def test_top_is_zero():
    assert view_offset(text, "Line 000 some paragraph", 0, 10000) == 0

def test_anchor_found_at_line_start():
    o = view_offset(text, "Line 150 some paragraph text here", 5000, 10000)
    assert text[o:].startswith("Line 150")

def test_anchor_whitespace_normalised():
    o = view_offset(text, "Line   200\n some paragraph", 6600, 10000)
    assert text[o:].startswith("Line 200")

def test_anchor_far_from_estimate_still_found():
    o = view_offset(text, "Line 010 some paragraph", 9000, 10000)
    assert text[o:].startswith("Line 010")

def test_no_anchor_uses_proportion_snapped_to_line():
    o = view_offset(text, "", 5000, 10000)
    assert text[o - 1] == "\n" and abs(o - len(text) // 2) < 50

def test_missing_anchor_falls_back():
    o = view_offset(text, "not on the page at all xyz", 2500, 10000)
    assert text[o - 1] == "\n"

def test_zero_height():
    assert view_offset(text, "", 0, 0) == 0
