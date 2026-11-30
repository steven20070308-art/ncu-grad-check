"""畢業學分檢核引擎（規則引擎，不使用 AI）。各系共用，規則寫在 rules/*.json。

計算一律由程式完成，結果可重現、可驗證；AI 只負責解析輸入與白話解釋。
網頁版 web/gradcheck.js 是同一套邏輯，web/test_parity.js 會逐項比對兩者結果。

認列順序：必修 → 擇N必修 → 國文/外文/通識 → 體育/服務學習 → 選修規則 → 其餘為自由選修
用法：python engine.py rules/ba_114.json rules/programs_114.json data/sample_transcript.json [--project]
"""
import json
import sys

PASS_SCORE = 60
PROJECT = False  # True 時把「未到」(修課中)視為預計及格，用來試算本學期修完後的狀態
IN_PROGRESS = ("未到",)


def passed(record, project=None):
    """及格判定：數字成績 >= 60，或文字成績含「通過」但不含「不通過」（例：一般課程不通過）。"""
    project = PROJECT if project is None else project
    grade = str(record.get("grade", "")).strip()
    if "通過" in grade:
        return "不通過" not in grade
    if project and grade in IN_PROGRESS:
        return True
    try:
        return float(grade) >= PASS_SCORE
    except ValueError:
        return False  # 停修、未到、空白等一律視為未取得


def _score(record):
    """把成績轉成數字，用來在重修時挑出最高分那次；文字成績（通過、停修…）回傳 -1。"""
    try:
        return float(str(record.get("grade", "")).strip())
    except ValueError:
        return -1.0


def counted_records(transcript, project=None):
    """取得會採計的修課紀錄：只留及格（或試算時修課中）的課，同一課號只算一次。

    成績單可能因重修、重複貼上而出現同一課號多次；學分與門數都只採計一次，
    保留分數最高的那筆（文字成績「通過」視為及格、排在數字成績之後）。"""
    best = {}
    for r in transcript:
        if not passed(r, project):
            continue
        cur = best.get(r["code"])
        if cur is None or _score(r) > _score(cur):
            best[r["code"]] = r
    return list(best.values())


def duplicate_codes(transcript, project=None):
    """及格紀錄中出現不只一次的課號 → 次數（給畫面提示用）。"""
    n = {}
    for r in transcript:
        if passed(r, project):
            n[r["code"]] = n.get(r["code"], 0) + 1
    return {k: v for k, v in n.items() if v > 1}


def matches(record, rule):
    """判斷一筆修課紀錄是否符合規則的 match 條件。"""
    m = rule.get("match", {})
    if "code_prefix" in m and not any(record["code"].startswith(p) for p in m["code_prefix"]):
        return False
    if "attr" in m and record["attr"] not in m["attr"]:
        return False
    if any(word in record["name"] for word in rule.get("exclude_name_contains", [])):
        return False
    return True


def _sum(rs):
    """一組修課紀錄的學分合計。"""
    return sum(r["credits"] for r in rs)


def _has_prefix(code, prefixes):
    """課號是否以任一指定開頭（例：BA、IM）；prefixes 為空時一律回傳 False。"""
    return any(code.startswith(p) for p in prefixes or [])


def check_program(program, transcript, project=None, dept_rules=None):
    """檢核單一學分學程：各組最低門數/學分 + 總學分。
    equiv：可互相替代的課號（例：BA3004 或 IM1018）只算一門；實習有認列上限。"""
    records = counted_records(transcript, project)
    counted = set()
    groups = []
    for g in program["groups"]:
        hits = [r for r in records if r["code"] in g["courses"] and r["code"] not in counted]
        for eq in g.get("equiv", []):
            in_eq = [r for r in hits if r["code"] in eq]
            if len(in_eq) > 1:
                hits = [r for r in hits if r not in in_eq[1:]]
        counted.update(r["code"] for r in hits)
        credits = min(_sum(hits), g["max_credits"]) if g.get("max_credits") else _sum(hits)  # 例：國際事務每領域最多 8 學分
        # 「N 類選 M 類，各類至少一門」：categories 是課號→類別
        cats = len({g["categories"][r["code"]] for r in hits}) if g.get("categories") else None
        done = (len(hits) >= (g.get("min_courses") or 0) and credits >= (g.get("min_credits") or 0)
                and (not g.get("min_categories") or cats >= g["min_categories"]))
        groups.append({"id": g["id"], "got": len(hits), "need": g.get("min_courses") or 0, "got_credits": credits,
                       "need_credits": g.get("min_credits"), "got_categories": cats,
                       "need_categories": g.get("min_categories"), "done": done,
                       "courses": [r["code"] for r in hits], "options": list(g["courses"])})
    intern = [r for r in records if _has_prefix(r["code"], program.get("internship_prefix"))]
    intern_credits = min(_sum(intern), program.get("internship_max_credits", 0))
    credits = sum(g["got_credits"] for g in groups) + intern_credits
    college = (dept_rules or {}).get("college")
    eligible = (college not in program.get("exclude_colleges", [])
                and ("include_colleges" not in program or college in program["include_colleges"]))
    manual = bool(program.get("manual"))  # PDF 沒有列課號，無法自動判斷
    courses = sum(g["got"] for g in groups)
    return {"name": program["name"], "groups": groups, "credits": credits, "need": program["min_credits"],
            "eligible": eligible, "manual": manual, "courses": courses, "need_courses": program.get("min_courses"),
            "done": (not manual and credits >= program["min_credits"] and courses >= (program.get("min_courses") or 0)
                     and all(g["done"] for g in groups))}


def _program_set(programs, names, core_only, exclude):
    """取出指定學程的所有課號，供「學程課可抵選修」類規則使用。

    core_only=True 時只取學程的必修／必選（略過學程自己的「選修」群組）；
    exclude 是要排除的課號開頭，例如本系課號不重複算進外系學程。
    """
    s = set()
    for n in names:
        for g in programs.get(n, {}).get("groups", []):
            if core_only and g["id"] == "選修":
                continue
            s.update(k for k in g["courses"] if not _has_prefix(k, exclude))
    return s


def check(rules, transcript, programs=None, project=None, selected=()):
    """依某一系的規則檔檢核一份成績單，回傳完整的檢核報告（dict）。

    rules      ：rules/<系>_<學年>.json 讀進來的規則
    transcript ：修課紀錄清單，每筆含 code、name、attr、credits、grade
    programs   ：學分學程／微學程規則（rules/programs_*.json）
    project    ：True 時把修課中的課當作會及格，用來試算本學期結束後的狀態
    selected   ：使用者勾選要檢核的學程代碼

    每門課只會被認列進「一個」分類（用 used / elect_used 記錄），
    所以各分類學分加總不會重複，graduation_status 才能把缺口相加。
    """
    project = PROJECT if project is None else project
    programs = programs or {}
    records = counted_records(transcript, project)
    used, elect_used = set(), set()  # used：必修與共同科目；elect_used：選修類擇N與獨占型選修規則
    rep = {"required": {}, "choose": [], "buckets": [], "counts": [], "electives": [], "caps": []}

    # 1. 必修：依課號逐門比對
    for group, courses in rules["required_courses"].items():
        done, todo = [], []
        for c in courses:
            hit = next((r for r in records if r["code"] in c["codes"] and r["code"] not in used), None)
            if hit:
                used.add(hit["code"])
                done.append(c)
            else:
                todo.append(c)
        rep["required"][group] = {"done_credits": sum(c["credits"] for c in done),
                                  "need_credits": sum(c["credits"] for c in courses), "todo": todo}

    # 2. 擇N（例：經濟系六科擇三、財金系法律三擇二）
    for g in rules.get("choose_groups", []):
        codes = [x for c in g["courses"] for x in c["codes"]]
        hits = [r for r in records if r["code"] in codes and r["code"] not in used
                and r["code"] not in elect_used][:g["pick"]]
        (elect_used if g.get("elective") else used).update(r["code"] for r in hits)
        have = [r["code"] for r in hits]
        rep["choose"].append({"id": g["id"], "pick": g["pick"], "got": len(hits), "elective": bool(g.get("elective")),
                              "courses": have, "options": [c for c in g["courses"] if not set(c["codes"]) & set(have)]})

    # 3. 學分類別（國文、外文、通識），超修部分可設認列上限
    bucket_excess, overflow_for_caps = 0, 0
    for b in rules["credit_buckets"]:
        hits = [r for r in records if r["code"] not in used and matches(r, b)]
        used.update(r["code"] for r in hits)
        got = _sum(hits)
        over = max(0, got - b["min_credits"])
        over_max = b.get("overflow_max", float("inf"))
        bucket_excess += max(0, over - over_max)
        if "overflow_max" in b:
            overflow_for_caps += min(over, over_max)
        rep["buckets"].append({"id": b["id"], "got": got, "need": b["min_credits"],
                               "courses": [r["code"] for r in hits], "note": b.get("note"),
                               "overflow": over, "overflow_max": b.get("overflow_max")})

    # 4. 次數類（體育、服務學習）
    for c in rules["count_requirements"]:
        hits = [r for r in records if matches(r, c)]
        used.update(r["code"] for r in hits)
        rep["counts"].append({"id": c["id"], "got": len(hits), "need": c["min_count"], "note": c.get("note")})

    # 5. 選修規則（各系不同）
    for e in rules.get("elective_rules", []):
        t = e["type"]
        if t == "program_core":
            s = _program_set(programs, e["programs"], True, [])
            hits = [r for r in records if r["code"] not in used and r["code"] not in elect_used
                    and r["code"] in s][:e["min_courses"]]
        elif t == "prefix":
            hits = [r for r in records if r["code"] not in used and r["credits"] > 0
                    and _has_prefix(r["code"], e["code_prefix"])
                    and not any(w in r["name"] for w in e.get("exclude_name_contains", []))
                    and r["code"] not in e.get("exclude_codes", [])
                    and (r["code"] not in elect_used or (not e.get("exclusive") and e.get("include_choose")))]
        elif t == "program_set":
            s = _program_set(programs, e["programs"], False, e.get("exclude_prefix"))
            hits = [r for r in records if r["code"] not in used and r["code"] in s]
        elif t == "outside":  # 外系課程：排除指定開頭的課號與指定屬性（通識、體育…）
            hits = [r for r in records if r["code"] not in used and r["code"] not in elect_used and r["credits"] > 0
                    and not _has_prefix(r["code"], e["exclude_prefix"]) and r["attr"] not in e.get("exclude_attr", [])]
        elif t == "elective_total":
            hits = [r for r in records if r["code"] not in used and r["credits"] > 0
                    and r["attr"] not in e.get("exclude_attr", [])]
        else:
            raise ValueError(f"未知的選修規則型別：{t}")
        if e.get("exclusive"):
            elect_used.update(r["code"] for r in hits)
        res = {"id": e["id"], "type": t, "got_courses": len(hits), "got_credits": _sum(hits),
               "need_courses": e.get("min_courses"), "need_credits": e.get("min_credits"),
               "courses": [r["code"] for r in hits], "note": e.get("note")}
        res["done"] = ((res["need_courses"] is None or res["got_courses"] >= res["need_courses"])
                       and (res["need_credits"] is None or res["got_credits"] >= res["need_credits"]))
        rep["electives"].append(res)

    # 6. 認列上限（例：資管系外系選修至多 12 學分）
    choose_codes = {x for g in rules.get("choose_groups", []) for c in g["courses"] for x in c["codes"]}
    cap_excess = 0
    for cap in rules.get("total_caps", []):
        pool = [r for r in records if r["code"] not in used and r["code"] not in choose_codes
                and r["credits"] > 0 and not _has_prefix(r["code"], cap.get("exclude_prefix"))]
        raw = _sum(pool) + overflow_for_caps
        credits = raw
        for sc in cap.get("sub_caps", []):
            sub = _sum([r for r in pool if _has_prefix(r["code"], sc["code_prefix"])])
            credits -= max(0, sub - sc["max"])
        counted = min(credits, cap["max"])
        cap_excess += raw - counted
        rep["caps"].append({"id": cap["id"], "got": credits, "max": cap["max"], "counted": counted,
                            "note": cap.get("note")})

    # 7. 沒被任何分類認列的課，算自由選修；總學分扣掉超過認列上限的部分與不計學分的進修英文
    free = [r for r in records if r["code"] not in used and r["code"] not in elect_used and r["credits"] > 0]
    rep["free_elective_credits"] = _sum(free)
    rep["total"] = {"got": _sum([r for r in records if "進修英文" not in r["name"]]) - bucket_excess - cap_excess,
                    "need": rules["min_total_credits"]}
    # 試算模式下另外算一次「只看已取得」的總學分，讓畫面與 AI 能把已取得和修課中分開講
    rep["earned"] = check(rules, transcript, programs, False, ())["total"]["got"] if project else rep["total"]["got"]
    rep["ongoing"] = rep["total"]["got"] - rep["earned"]
    passed_codes = {r["code"] for r in records}  # 之後重修及格的課，不再列為不及格
    rep["failed"] = [r for r in transcript if not passed(r, project) and r["code"] not in passed_codes
                     and str(r.get("grade", "")).strip() not in IN_PROGRESS]
    # 只檢核使用者勾選的學分學程；學程不影響畢業判定
    rep["programs"] = {k: check_program(programs[k], transcript, project, rules) for k in selected if k in programs}
    rep["notes"] = rules["warnings"]
    rep["graduation"] = graduation_status(rep)
    return rep


def graduation_status(rep):
    """畢業判定：總學分夠「而且」每一項規定都完成才算達到畢業條件（與網頁版 graduationStatus 相同）。"""
    unmet = []
    for g, v in rep["required"].items():
        if v["done_credits"] < v["need_credits"]:
            unmet.append({"id": g, "gap": v["need_credits"] - v["done_credits"], "unit": "學分"})
    for g in rep["choose"]:
        if g["got"] < g["pick"]:
            unmet.append({"id": g["id"], "gap": g["pick"] - g["got"], "unit": "門"})
    for b in rep["buckets"]:
        if b["got"] < b["need"]:
            unmet.append({"id": b["id"], "gap": b["need"] - b["got"], "unit": "學分"})
    for c in rep["counts"]:
        if c["got"] < c["need"]:
            unmet.append({"id": c["id"], "gap": c["need"] - c["got"], "unit": "次"})
    for e in rep["electives"]:
        if e["done"]:
            continue
        if e["need_courses"] and e["got_courses"] < e["need_courses"]:
            unmet.append({"id": e["id"], "gap": e["need_courses"] - e["got_courses"], "unit": "門"})
        else:
            unmet.append({"id": e["id"], "gap": e["need_credits"] - e["got_credits"], "unit": "學分"})
    total_gap = max(0, rep["total"]["need"] - rep["total"]["got"])
    # 各分類的學分缺口加總（同一門課只會算進一個分類，所以可以相加）：
    # 必修＋擇修（每門以 3 學分估）＋國文/外文/通識等學分類別＋選修規則；
    # 選修只規定門數時，每門至少以 1 學分計，確保這是「至少」的下限。
    category_gap = (sum(v["need_credits"] - v["done_credits"] for v in rep["required"].values())
                    + sum(3 * max(0, g["pick"] - g["got"]) for g in rep["choose"])
                    + sum(max(0, b["need"] - b["got"]) for b in rep["buckets"])
                    + sum(0 if e["done"] else max(max(0, (e["need_credits"] or 0) - e["got_credits"]),
                                                  max(0, (e["need_courses"] or 0) - e["got_courses"]))
                          for e in rep["electives"]))
    return {"graduated": total_gap == 0 and not unmet, "total_gap": total_gap,
            "min_more": max(total_gap, category_gap), "category_gap": category_gap, "unmet": unmet}


def print_report(rules, rep):
    """在終端機印出檢核報告（Python CLI 用；網頁版畫面在 web/template.html）。"""
    print(f"=== {rules['dept']} {rules['entry_year']} 學年度入學 畢業學分檢核 ===\n")
    t = rep["total"]
    print(f"總學分：{t['got']} / {t['need']}（已取得 {rep['earned']}、修課中 {rep['ongoing']}）")
    gs = rep["graduation"]
    if gs["graduated"]:
        print("✓ 已達畢業條件\n")
    else:
        items = "、".join(f"{u['id']}還差{u['gap']}{u['unit']}" for u in gs["unmet"])
        print("✗ 尚未達畢業條件：" + (f"至少還要修 {gs['min_more']} 學分" if gs["min_more"] > 0 else "總學分已達，但分類要求未完成")
              + (f"；未完成：{items}" if items else "") + "\n")
    for group, g in rep["required"].items():
        print(f"【{group}】{g['done_credits']} / {g['need_credits']}")
        for c in g["todo"]:
            print(f"   - 未修：{c['name']} {c['codes'][0]}（{c['credits']}學分，建議 {c['term']}）")
    for g in rep["choose"]:
        print(f"【{g['id']}】{g['got']} / {g['pick']} 門  可選：" + "、".join(c["name"] for c in g["options"]))
    print()
    for b in rep["buckets"]:
        status = "✓" if b["got"] >= b["need"] else f"還差 {b['need'] - b['got']}"
        print(f"【{b['id']}】{b['got']} / {b['need']}  {status}")
        if b["note"]:
            print(f"   ⚠ {b['note']}")
    for c in rep["counts"]:
        status = "✓" if c["got"] >= c["need"] else f"還差 {c['need'] - c['got']} 次"
        print(f"【{c['id']}】{c['got']} / {c['need']} 次  {status}")
    for e in rep["electives"]:
        need = "、".join(x for x in [f"{e['need_courses']} 門" if e["need_courses"] else "",
                                      f"{e['need_credits']} 學分" if e["need_credits"] else ""] if x)
        print(f"【{e['id']}】{e['got_courses']} 門 {e['got_credits']} 學分（需 {need}）{'✓' if e['done'] else ''}")
    for c in rep["caps"]:
        print(f"【{c['id']}】{c['got']} 學分，認列 {c['counted']} / 上限 {c['max']}")
    print(f"【自由選修】目前 {rep['free_elective_credits']} 學分")
    if rep["failed"]:
        print("\n未通過課程：", ", ".join(r["code"] for r in rep["failed"]))
    print("\n提醒：")
    for n in rep["notes"]:
        print(f" - {n}")


def print_programs(rep, questions):
    """印出使用者勾選的學分學程進度；questions 是需要向系辦確認的事項。"""
    print("\n=== 學分學程 ===")
    for r in rep["programs"].values():
        mark = "✓ 已修畢" if r["done"] else f"還差 {max(0, r['need'] - r['credits'])} 學分"
        print(f"【{r['name']}】{r['credits']} / {r['need']}  {mark}")
        for g in r["groups"]:
            if g["need"]:
                ok = "✓" if g["got"] >= g["need"] else f"還差 {g['need'] - g['got']} 門"
                print(f"   {g['id']}：{g['got']} / {g['need']} 門 {ok}")
    if questions:
        print("\n待確認：")
        for q in questions:
            print(f" - {q}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--project"]
    PROJECT = "--project" in sys.argv
    with open(args[0], encoding="utf-8") as f:
        rules = json.load(f)
    with open(args[1], encoding="utf-8") as f:
        programs = json.load(f)
    questions = programs.get("open_questions", [])
    programs = programs["programs"]
    transcript = []
    for path in args[2:]:
        with open(path, encoding="utf-8") as f:
            transcript += json.load(f)
    if PROJECT:
        print("※ 試算模式：本學期修課中的課程視為及格\n")
    rep = check(rules, transcript, programs, selected=list(programs))
    print_report(rules, rep)
    print_programs(rep, questions)
