"""把 gradcheck.js、規則檔與範例資料內嵌進 template.html，產生單一檔案 docs/index.html。
規則只維護 rules/ 一份，網頁與 Python 共用。執行：python web/build.py
"""
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
html = (root / "web/template.html").read_text(encoding="utf-8")
js = lambda p: json.dumps(json.loads((root / p).read_text(encoding="utf-8")), ensure_ascii=False)
parts = {
    "/*__GRADCHECK_JS__*/": (root / "web/gradcheck.js").read_text(encoding="utf-8"),
    "/*__DEPT_RULES__*/[]": "[" + ",".join(js(f"rules/{d}.json") for d in ["ba_114", "im_114", "fm_113", "ec_114", "op_114", "op_115", "ph_114_a", "ph_114_b", "cm_114", "ma_114_cds", "ma_114_ms"]) + "]",
    "/*__PROGRAMS_114__*/null": js("rules/programs_114.json"),
    "/*__MODULE_RULES__*/null": js("rules/modules_115.json"),
    '/*__SAMPLE_PASTE__*/""': json.dumps((root / "data/sample_paste.txt").read_text(encoding="utf-8"), ensure_ascii=False),
}
offerings_115_1 = sorted((root / "data/115-1").glob("offerings_1151_*.txt"))
offerings_115_2 = sorted((root / "data/115-2").glob("offerings_1152_*.txt"))
if not offerings_115_1 or not offerings_115_2:
    raise SystemExit("缺少 data/115-1 或 data/115-2 的開課資料")
parts["/*__OFFERINGS_115_1__*/[]"] = json.dumps(
    [f.read_text(encoding="utf-8") for f in offerings_115_1], ensure_ascii=False
)
parts["/*__OFFERINGS_115_2__*/[]"] = json.dumps(
    [f.read_text(encoding="utf-8") for f in offerings_115_2], ensure_ascii=False
)
for k, v in parts.items():
    assert k in html, f"template 缺少 {k}"
    html = html.replace(k, v.replace("</script", "<\\/script"))
(root / "docs").mkdir(exist_ok=True)
(root / "docs/index.html").write_text(html, encoding="utf-8")
print(f"docs/index.html generated ({len(html.encode()) // 1024} KB)")
