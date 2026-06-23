"""
PC 건강검진 — 웹 검증 서버 (MVP)
- POST /upload : 측정 JSON 업로드 → 검증 ID + 공유링크 반환
- GET  /verify/<id> : 서버가 렌더링한 검증 인증서 (판매자 변조 불가)
- GET  /            : 랜딩(설명 + 다운로드 안내)

실행: pip install flask  →  python app.py
저장: SQLite (certs.db). 외부 의존성 Flask 하나뿐.
"""
import sqlite3, json, hashlib, secrets, datetime, os
from flask import Flask, request, jsonify, abort, Response

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(APP_DIR, "certs.db")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000")  # 배포 시 도메인으로

app = Flask(__name__)


def db():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS certs(
        id TEXT PRIMARY KEY, data TEXT, server_hash TEXT, created_at TEXT)""")
    return c


def clamp(n):
    return max(0, min(100, round(n)))


def durability(d):
    """make_certificate.ps1의 내구도 로직 포팅."""
    age = (d.get("used_days") or 365) / 365.0
    is_laptop = (d.get("specs", {}).get("form_factor") == "laptop")
    rows, total, wsum = [], 0.0, 0

    def add(label, score, wt, note):
        nonlocal total, wsum
        if score is None:
            return
        total += score * wt / 100.0
        wsum += wt
        rows.append((f"{label} ({wt}%)", f"<b>{score}</b>점　<span class='muted'>{note}</span>"))

    ssd = (d.get("ssd") or [None])[0]
    ssd_score, ssd_note = None, ""
    if ssd:
        if ssd.get("source") == "smartctl" and ssd.get("percentage_used") is not None:
            sc = 100 - int(ssd["percentage_used"])
            poh = ssd.get("power_on_hours") or 0
            if poh > 20000: sc -= 20
            elif poh > 10000: sc -= 10
            if ssd.get("verdict") == "OLDER_THAN_OS":
                sc -= 5; ssd_note = "재사용·"
            sp = ssd.get("available_spare")
            if sp and int(sp) <= 20: sc -= 20
            tp = ssd.get("temp_c")
            if tp and int(tp) >= 70: sc -= 5
            ssd_score = clamp(sc)
            ssd_note += f"수명{ssd['percentage_used']}%·가동{round(poh/10000,1)}만h"
        elif ssd.get("wear") is not None:
            ssd_score = clamp(100 - int(ssd["wear"])); ssd_note = f"마모{ssd['wear']}%"

    g = d.get("gpu", {})
    gpu_score = clamp(100 - 4*age - (5 if g.get("modified") else 0)
                      - (5 if g.get("temp_idle") and int(g["temp_idle"]) >= 60 else 0))
    cpu_score = clamp(100 - 2*age)
    ram_score = clamp(100 - 1*age)
    board_score = clamp(100 - 3*age)
    bat_score = None
    if d.get("battery") and d["battery"].get("health_pct"):
        bs = int(d["battery"]["health_pct"]); cc = d["battery"].get("cycle_count") or 0
        if cc > 1000: bs -= 15
        elif cc > 600: bs -= 5
        bat_score = clamp(bs)

    w = ({"ssd":25,"gpu":20,"bat":25,"board":10,"cpu":10,"ram":10} if is_laptop
         else {"ssd":30,"gpu":30,"bat":0,"board":20,"cpu":10,"ram":10})
    add("SSD", ssd_score, w["ssd"], ssd_note)
    add("GPU", gpu_score, w["gpu"], "전력제한 변조" if g.get("modified") else "변조 흔적 없음")
    if bat_score is not None:
        add("배터리", bat_score, w["bat"], f"수명 {d['battery']['health_pct']}% · 사이클 {d['battery'].get('cycle_count')}회")
    add("메인보드", board_score, w["board"], f"사용 {round(age,1)}년")
    add("CPU", cpu_score, w["cpu"], "거의 무열화")
    add("RAM", ram_score, w["ram"], "무열화")

    tot = round(total / wsum * 100) if wsum else 0
    grade = ("최상 · 거의 새것" if tot >= 90 else "양호 · 좋은 매물" if tot >= 80
             else "보통" if tot >= 65 else "주의 · 네고요인" if tot >= 50 else "위험")
    return tot, grade, rows


def render_cert(cert_id, d, created_at, server_hash):
    s = d.get("specs", {})
    ssd0 = next((x for x in d.get("ssd", []) if x.get("serial")), None)
    sn = f"  <span class='muted'>(S/N: {ssd0['serial']})</span>" if ssd0 else ""
    tot, dgrade, drows = durability(d)

    def table(rows):
        return "<table>" + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"

    spec_rows = [("CPU", s.get("cpu","-")), ("GPU", s.get("gpu","-")),
                 ("RAM", f"{s.get('ram_gb','?')}GB / {s.get('ram_speed','?')}MT/s"),
                 ("저장장치", f"{s.get('storage','-')}{sn}"),
                 ("메인보드", s.get("motherboard","-")), ("OS", s.get("os","-")),
                 ("사용기간", f"{d.get('used_days','?')}일")]

    ssd_rows = []
    for x in d.get("ssd", []):
        if x.get("source") == "smartctl":
            parts = []
            if x.get("percentage_used") is not None: parts.append(f"수명소모 {x['percentage_used']}%")
            if x.get("power_on_hours"): parts.append(f"가동 {x['power_on_hours']}h")
            if x.get("data_written"): parts.append(f"총기록 {x['data_written']}")
            if x.get("temp_c"): parts.append(f"{x['temp_c']}°C")
            if x.get("available_spare"): parts.append(f"예비 {x['available_spare']}%")
            life = " · ".join(parts) + f" · 건강 {x.get('health','-')}"
            if x.get("verdict") == "OLDER_THAN_OS": life += " ⚠재사용 추정"
        else:
            life = f"마모 {x.get('wear','?')}%"
        ssd_rows.append((x.get("name","SSD"), life))

    g = d.get("gpu", {})
    gpu_mod = ("⚠ 전력제한 변경됨" if g.get("modified") else "기본 전력제한 유지 (변조 흔적 없음)")
    gpu_rows = [("VBIOS", g.get("vbios","-")), ("유휴온도", f"{g.get('temp_idle','-')}C / 팬 {g.get('fan_pct','-')}%"),
                ("전력제한", gpu_mod)]

    flags = d.get("flags", [])
    flag_block = ("<p class='ok'>✅ 혹사·채굴 의심 신호 없음</p>" if not flags
                  else "<ul class='warn'>" + "".join(f"<li>{f}</li>" for f in flags) + "</ul>")
    dur_color = "#16a34a" if tot >= 80 else "#d97706" if tot >= 50 else "#dc2626"

    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PC 건강검진 검증 · {cert_id}</title><style>
body{{font-family:'Malgun Gothic',sans-serif;max-width:780px;margin:24px auto;color:#1f2937;padding:0 16px}}
h1{{font-size:22px;border-bottom:3px solid #111;padding-bottom:8px}}
h2{{font-size:17px;margin-top:26px}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
td{{border:1px solid #e5e7eb;padding:8px 10px;font-size:14px}}
td:first-child{{background:#f9fafb;font-weight:600;width:32%}}
.verified{{background:#ecfdf5;border:1px solid #6ee7b7;color:#065f46;border-radius:8px;padding:10px 14px;margin:12px 0;font-weight:600}}
.durbox{{display:flex;align-items:center;gap:16px;background:#f0fdf4;border:1px solid #bbf7d0;border-radius:10px;padding:16px 20px;margin-top:12px}}
.durscore{{font-size:42px;font-weight:800;color:{dur_color};line-height:1}}
.durscore span{{font-size:18px;color:#9ca3af}}
.muted{{color:#6b7280}} .ok{{color:#16a34a;font-weight:600}} .warn{{color:#b91c1c}}
.foot{{margin-top:30px;font-size:12px;color:#6b7280;border-top:1px solid #e5e7eb;padding-top:12px}}
.hash{{font-family:monospace;background:#f3f4f6;padding:2px 6px;border-radius:4px}}
</style></head><body>
<h1>🖥️ 중고 PC 건강검진 — 서버 검증 인증서</h1>
<div class="verified">✅ 이 인증서는 서버에 보관된 측정 데이터로, 판매자가 수정할 수 없습니다. · 검증ID <b>{cert_id}</b></div>
<div class="durbox"><div class="durscore">{tot}<span>/100</span></div>
<div>🛡️ 내구도(상태) 점수<br><b>{dgrade}</b></div></div>
<h2>🛡️ 부품별 내구도</h2>{table(drows)}
<h2>📋 사양 <span style="font-size:12px;color:#2563eb">— 판매글과 모델명 대조 (바꿔치기 방지)</span></h2>{table(spec_rows)}
<h2>💾 SSD 수명/혹사</h2>{table(ssd_rows)}
<h2>🎮 GPU 포렌식</h2>{table(gpu_rows)}
<h2>🔎 종합 판정</h2>{flag_block}
<div class="foot">
<p>서버 측정시각: {created_at} · 무결성 해시 <span class="hash">{server_hash[:16]}</span></p>
<p>※ 소프트웨어 자가검진 기반. GPU 채굴 여부는 100% 단정 불가(실물 병행 확인 권장).</p>
</div></body></html>"""


@app.route("/upload", methods=["POST"])
def upload():
    try:
        d = request.get_json(force=True)
    except Exception:
        return jsonify(error="invalid json"), 400
    if not isinstance(d, dict) or "specs" not in d:
        return jsonify(error="missing specs"), 400
    raw = json.dumps(d, ensure_ascii=False, sort_keys=True)
    server_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    cid = secrets.token_urlsafe(5)
    created = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c = db()
    c.execute("INSERT INTO certs VALUES(?,?,?,?)", (cid, raw, server_hash, created))
    c.commit(); c.close()
    return jsonify(id=cid, url=f"{BASE_URL}/verify/{cid}", hash=server_hash[:16])


@app.route("/verify/<cid>")
def verify(cid):
    c = db()
    row = c.execute("SELECT data, server_hash, created_at FROM certs WHERE id=?", (cid,)).fetchone()
    c.close()
    if not row:
        abort(404)
    d = json.loads(row[0])
    return Response(render_cert(cid, d, row[2], row[1]), mimetype="text/html")


@app.route("/")
def home():
    return Response("""<!DOCTYPE html><html lang=ko><meta charset=UTF-8>
<body style="font-family:sans-serif;max-width:640px;margin:40px auto;padding:0 16px">
<h1>🖥️ 중고 PC 건강검진</h1>
<p>중고 PC 살 때 <b>판매자에게 검증 인증서를 요구하세요.</b> 채굴·수명·부품 바꿔치기를 데이터로 확인합니다.</p>
<p><b>판매자</b>: 무료 진단기를 받아 실행 → 검증링크를 구매자에게 공유.</p>
<p>[다운로드 버튼 자리 / 쿠팡 제휴 자리]</p>
</body></html>""", mimetype="text/html")


if __name__ == "__main__":
    # 로컬: python app.py / 배포(Render): gunicorn app:app (PORT 자동 주입)
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
