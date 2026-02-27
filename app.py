"""
DropSafe — Complete Backend v3
==============================
New in v3:
  - Nurse accounts (register under a hospital with PIN code)
  - Admin accounts (hospital admins see all nurses)
  - Per-bed bag weight + threshold overrides
  - Persistent alerts (only cleared by physical bag replacement)
  - Nurse handover system (transfer bed authority via PIN)
  - Nurse availability tracking (available / busy / absent)

Run: python app.py
"""

import hashlib, secrets, threading, time, random, string
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

# ═══════════════════════════════════════════════════════════
#  IN-MEMORY STORE
# ═══════════════════════════════════════════════════════════
_lock = threading.Lock()

# HOSPITALS  { email → { password_hash, hospital_name, token, role:'admin', settings, ... } }
HOSPITALS: dict = {}

# NURSES     { nurse_id → { name, email, pin, hospital_token, assigned_beds:[],
#                           status:'available'|'busy'|'absent',
#                           handover_to: nurse_id|None,
#                           token: str } }
NURSES: dict = {}

# NURSE_TOKENS  { token → nurse_id }
NURSE_TOKENS: dict = {}

# NURSE_PINS    { hospital_token → { pin → nurse_id } }  fast PIN lookup
NURSE_PINS: dict = {}

# TOKENS (hospital admins)  { token → email }
TOKENS: dict = {}

# BEDS   { hospital_token → { bed_id → { ...latest reading, bed_settings, active_alert } } }
BEDS: dict = {}

# HISTORY  { hospital_token → { bed_id → [...] } }
HISTORY: dict = {}

# HANDOVER_LOG  { hospital_token → [...] }
HANDOVER_LOG: dict = {}

# ACTIVE_ALERTS  { hospital_token → { bed_id → { created_at, pct, status, acked_by } } }
# Persistent — only cleared when weight jumps (bag replaced)
ACTIVE_ALERTS: dict = {}

# DEVICE_REGISTRY  { hospital_token → [...] }
DEVICE_REGISTRY: dict = {}


# ═══════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════

def _hash(pw): return hashlib.sha256(pw.encode()).hexdigest()
def _now():    return datetime.now().isoformat()
def _now_str(): return datetime.now().strftime("%H:%M:%S")

def _gen_pin(hospital_token):
    """Generate a unique 5-digit PIN for a nurse in this hospital."""
    used = set(NURSE_PINS.get(hospital_token, {}).keys())
    while True:
        pin = ''.join(random.choices(string.digits, k=5))
        if pin not in used:
            return pin

def _token_from_request():
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "): return auth[7:].strip()
    body = request.get_json(silent=True) or {}
    return body.get("token")

def _validate_admin(token):
    if not token: return None, None
    with _lock:
        email = TOKENS.get(token)
        h = HOSPITALS.get(email) if email else None
    return email, h

def _validate_nurse(token):
    if not token: return None, None
    with _lock:
        nid = NURSE_TOKENS.get(token)
        n   = NURSES.get(nid) if nid else None
    return nid, n

def _get_auth():
    """Returns (entity_id, entity, role) where role is 'admin' or 'nurse'."""
    token = _token_from_request()
    email, h = _validate_admin(token)
    if h: return email, h, 'admin'
    nid, n = _validate_nurse(token)
    if n: return nid, n, 'nurse'
    return None, None, None

def _require_admin():
    token = _token_from_request()
    email, h = _validate_admin(token)
    if not h: return None, None, (jsonify({"error":"Unauthorized"}), 401)
    return email, h, None

def _nurse_hospital_token(nurse):
    return nurse.get("hospital_token")

def _set_active_alert(hospital_token, bed_id, pct, status):
    """Create or update a persistent alert for a bed."""
    with _lock:
        if hospital_token not in ACTIVE_ALERTS:
            ACTIVE_ALERTS[hospital_token] = {}
        existing = ACTIVE_ALERTS[hospital_token].get(bed_id)
        if not existing:
            ACTIVE_ALERTS[hospital_token][bed_id] = {
                "bed_id":     bed_id,
                "created_at": _now(),
                "pct":        pct,
                "status":     status,
                "acked_by":   None,
                "resolved":   False,
                "resolved_at": None,
            }
        else:
            existing["pct"]    = pct
            existing["status"] = status

def _resolve_alert(hospital_token, bed_id, reason="bag_replaced"):
    """Mark a persistent alert as resolved."""
    with _lock:
        alerts = ACTIVE_ALERTS.get(hospital_token, {})
        if bed_id in alerts:
            alerts[bed_id]["resolved"]    = True
            alerts[bed_id]["resolved_at"] = _now()
            alerts[bed_id]["resolve_reason"] = reason

def _get_assigned_nurse(hospital_token, bed_id):
    """Find which nurse is assigned to a bed (considering handovers)."""
    with _lock:
        for nid, nurse in NURSES.items():
            if nurse.get("hospital_token") != hospital_token: continue
            if bed_id in nurse.get("assigned_beds", []):
                # If this nurse has an active handover, return the receiving nurse
                if nurse.get("handover_to"):
                    receiver = NURSES.get(nurse["handover_to"])
                    if receiver: return nurse["handover_to"], receiver
                return nid, nurse
    return None, None


# ═══════════════════════════════════════════════════════════
#  SEED DEMO DATA
# ═══════════════════════════════════════════════════════════

def _seed():
    demo_admins = [
        { "email": "demo@cityhospital.com", "password": "demo1234",
          "hospital_name": "City General Hospital", "facility_type": "govt_hospital",
          "first_name": "Admin", "last_name": "Demo",
          "city": "Pune", "token": "demo-token-001" },
        { "email": "admin@ramaimc.in", "password": "admin1234",
          "hospital_name": "Ram AI Medical Centre", "facility_type": "pvt_hospital",
          "first_name": "Admin", "last_name": "Ram",
          "city": "Mumbai", "token": "demo-token-002" },
    ]
    for u in demo_admins:
        tok = u["token"]
        HOSPITALS[u["email"]] = {
            "password_hash": _hash(u["password"]),
            "hospital_name": u["hospital_name"],
            "facility_type": u["facility_type"],
            "first_name": u["first_name"], "last_name": u["last_name"],
            "city": u.get("city",""), "token": tok,
            "role": "admin", "created_at": _now(),
            "settings": { "threshold_low":10, "threshold_crit":5, "bag_weight_g":500 },
        }
        TOKENS[tok] = u["email"]
        BEDS[tok] = {}; HISTORY[tok] = {}
        HANDOVER_LOG[tok] = []; ACTIVE_ALERTS[tok] = {}
        DEVICE_REGISTRY[tok] = []; NURSE_PINS[tok] = {}

    # Demo nurses for City General
    demo_nurses = [
        { "name":"Priya Sharma",  "email":"priya@cityhospital.com",  "pin":"11111", "assigned_beds":["BED_01","BED_02"], "status":"available" },
        { "name":"Anita Desai",   "email":"anita@cityhospital.com",   "pin":"22222", "assigned_beds":["BED_03","BED_04"], "status":"busy" },
        { "name":"Kavya Nair",    "email":"kavya@cityhospital.com",   "pin":"33333", "assigned_beds":["BED_05"],          "status":"available" },
        { "name":"Sunita Rao",    "email":"sunita@cityhospital.com",  "pin":"44444", "assigned_beds":[],                  "status":"absent" },
    ]
    for nd in demo_nurses:
        nid = secrets.token_hex(8)
        ntok = secrets.token_hex(20)
        NURSES[nid] = {
            "nurse_id": nid, "name": nd["name"], "email": nd["email"],
            "password_hash": _hash("nurse123"),
            "pin": nd["pin"], "hospital_token": "demo-token-001",
            "assigned_beds": nd["assigned_beds"], "status": nd["status"],
            "handover_to": None, "token": ntok, "created_at": _now(),
        }
        NURSE_TOKENS[ntok] = nid
        NURSE_PINS["demo-token-001"][nd["pin"]] = nid

    # Demo beds
    beds_cfg = {
        "demo-token-001": [
            { "bed_id":"BED_01", "ward":"ICU-A",  "w":481, "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_02", "ward":"ICU-A",  "w":213, "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_03", "ward":"Ward-B", "w":37,  "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_04", "ward":"Ward-B", "w":14,  "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_05", "ward":"Ward-C", "w":302, "full_w":500, "tl":10, "tc":5 },
        ],
        "demo-token-002": [
            { "bed_id":"BED_01", "ward":"OPD",     "w":320, "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_02", "ward":"OPD",     "w":155, "full_w":500, "tl":10, "tc":5 },
            { "bed_id":"BED_03", "ward":"Surgery", "w":22,  "full_w":500, "tl":10, "tc":5 },
        ],
    }
    for tok, cfgs in beds_cfg.items():
        for c in cfgs:
            w = c["w"]; fw = c["full_w"]
            pct = round((w/fw)*100, 1)
            st  = "OK" if pct > c["tl"] else ("CRITICAL" if pct < c["tc"] else "LOW")
            BEDS[tok][c["bed_id"]] = {
                "bed_id": c["bed_id"], "ward": c["ward"],
                "weight_grams": w, "pct_remaining": pct,
                "status": st, "last_seen": _now(),
                "online": True, "acknowledged": False,
                "bed_settings": {
                    "full_bag_weight_g": fw,
                    "threshold_low":  c["tl"],
                    "threshold_crit": c["tc"],
                    "use_custom": False,
                },
                "active_alert": None,
            }
            HISTORY[tok][c["bed_id"]] = []
            # Seed active alerts for low/crit beds
            if st in ("LOW","CRITICAL"):
                ACTIVE_ALERTS[tok][c["bed_id"]] = {
                    "bed_id": c["bed_id"], "created_at": _now(),
                    "pct": pct, "status": st,
                    "acked_by": None, "resolved": False, "resolved_at": None,
                }


# ═══════════════════════════════════════════════════════════
#  PAGE ROUTES
# ═══════════════════════════════════════════════════════════

@app.route("/")
def page_index():     return send_from_directory("static","index.html")
@app.route("/login")
def page_login():     return send_from_directory("static","login.html")
@app.route("/register")
def page_register():  return send_from_directory("static","register.html")
@app.route("/dashboard")
def page_dashboard(): return send_from_directory("static","dashboard.html")
@app.route("/devices")
def page_devices():   return send_from_directory("static","devices.html")
@app.route("/settings")
def page_settings():  return send_from_directory("static","settings.html")
@app.route("/nurses")
def page_nurses():    return send_from_directory("static","nurses.html")
@app.route("/handover")
def page_handover():  return send_from_directory("static","handover.html")


# ═══════════════════════════════════════════════════════════
#  AUTH — HOSPITAL ADMIN
# ═══════════════════════════════════════════════════════════

@app.route("/api/auth/register", methods=["POST"])
def api_admin_register():
    data = request.get_json() or {}
    for f in ["email","password","hospital_name","facility_type","first_name","last_name"]:
        if not data.get(f): return jsonify({"error":f"Missing: {f}"}), 400
    email = data["email"].lower().strip()
    if len(data["password"]) < 8: return jsonify({"error":"Password must be ≥ 8 chars"}), 400
    with _lock:
        if email in HOSPITALS: return jsonify({"error":"Email already registered"}), 409
        tok = secrets.token_hex(24)
        HOSPITALS[email] = {
            "password_hash": _hash(data["password"]),
            "hospital_name": data["hospital_name"],
            "facility_type": data["facility_type"],
            "first_name": data["first_name"], "last_name": data["last_name"],
            "city": data.get("city",""), "phone": data.get("phone",""),
            "token": tok, "role": "admin", "created_at": _now(),
            "settings": {"threshold_low":10,"threshold_crit":5,"bag_weight_g":500},
        }
        TOKENS[tok] = email
        BEDS[tok]={}; HISTORY[tok]={}; HANDOVER_LOG[tok]=[]
        ACTIVE_ALERTS[tok]={}; DEVICE_REGISTRY[tok]=[]; NURSE_PINS[tok]={}
    print(f"[REGISTER] {data['hospital_name']} ({email})")
    return jsonify({"token":tok,"hospital_name":data["hospital_name"],"email":email,
                    "first_name":data["first_name"],"last_name":data["last_name"],
                    "role":"admin"}), 201

@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data  = request.get_json() or {}
    email = data.get("email","").lower().strip()
    pw    = data.get("password","")
    with _lock:
        h = HOSPITALS.get(email)
    if not h or h["password_hash"] != _hash(pw):
        return jsonify({"error":"Invalid email or password"}), 401
    return jsonify({"token":h["token"],"hospital_name":h["hospital_name"],
                    "email":email,"first_name":h["first_name"],"last_name":h["last_name"],
                    "role":"admin","facility_type":h["facility_type"],
                    "city":h.get("city","")}), 200

@app.route("/api/auth/me", methods=["GET"])
def api_me():
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    if role == "admin":
        return jsonify({"role":"admin","hospital_name":e["hospital_name"],
                        "first_name":e["first_name"],"email":eid,
                        "token":e["token"]})
    else:
        return jsonify({"role":"nurse","name":e["name"],"email":e.get("email",""),
                        "pin":e["pin"],"hospital_token":e["hospital_token"],
                        "status":e["status"],"assigned_beds":e["assigned_beds"],
                        "nurse_id":eid})

@app.route("/api/auth/change-password", methods=["POST"])
def api_change_pw():
    email, h, err = _require_admin()
    if err: return err
    data = request.get_json() or {}
    if h["password_hash"] != _hash(data.get("current_password","")):
        return jsonify({"error":"Current password incorrect"}), 400
    np = data.get("new_password","")
    if len(np) < 8: return jsonify({"error":"≥ 8 characters required"}), 400
    with _lock: HOSPITALS[email]["password_hash"] = _hash(np)
    return jsonify({"ok":True})


# ═══════════════════════════════════════════════════════════
#  AUTH — NURSES
# ═══════════════════════════════════════════════════════════

@app.route("/api/nurse/register", methods=["POST"])
def api_nurse_register():
    """Nurse self-registers using the hospital token."""
    data = request.get_json() or {}
    for f in ["name","email","password","hospital_token"]:
        if not data.get(f): return jsonify({"error":f"Missing: {f}"}), 400
    htok = data["hospital_token"]
    # Verify hospital exists
    with _lock:
        hosp_email = TOKENS.get(htok)
        if not hosp_email: return jsonify({"error":"Invalid hospital token"}), 400
        # Check email not already used
        for nid,n in NURSES.items():
            if n.get("email","").lower() == data["email"].lower() and n["hospital_token"] == htok:
                return jsonify({"error":"Email already registered in this hospital"}), 409
        pin    = _gen_pin(htok)
        nid    = secrets.token_hex(8)
        ntok   = secrets.token_hex(20)
        nurse  = {
            "nurse_id": nid, "name": data["name"],
            "email": data["email"].lower().strip(),
            "password_hash": _hash(data["password"]),
            "pin": pin, "hospital_token": htok,
            "assigned_beds": [], "status": "available",
            "handover_to": None, "token": ntok, "created_at": _now(),
        }
        NURSES[nid] = nurse
        NURSE_TOKENS[ntok] = nid
        if htok not in NURSE_PINS: NURSE_PINS[htok] = {}
        NURSE_PINS[htok][pin] = nid
    hosp_name = HOSPITALS.get(hosp_email,{}).get("hospital_name","")
    print(f"[NURSE REGISTER] {data['name']} @ {hosp_name} (PIN:{pin})")
    return jsonify({"token":ntok,"nurse_id":nid,"name":data["name"],
                    "pin":pin,"hospital_name":hosp_name,"role":"nurse"}), 201

@app.route("/api/nurse/login", methods=["POST"])
def api_nurse_login():
    data  = request.get_json() or {}
    email = data.get("email","").lower().strip()
    pw    = data.get("password","")
    htok  = data.get("hospital_token","")
    with _lock:
        match = None
        for nid,n in NURSES.items():
            if (n.get("email","") == email and
                n["hospital_token"] == htok and
                n["password_hash"] == _hash(pw)):
                match = (nid, n); break
    if not match: return jsonify({"error":"Invalid credentials or hospital token"}), 401
    nid, n = match
    hosp_email = TOKENS.get(htok,"")
    hosp = HOSPITALS.get(hosp_email,{})
    return jsonify({"token":n["token"],"nurse_id":nid,"name":n["name"],
                    "pin":n["pin"],"role":"nurse",
                    "hospital_token":htok,
                    "hospital_name":hosp.get("hospital_name",""),
                    "assigned_beds":n["assigned_beds"],
                    "status":n["status"]}), 200


# ═══════════════════════════════════════════════════════════
#  NURSE MANAGEMENT (admin-only)
# ═══════════════════════════════════════════════════════════

@app.route("/api/nurses", methods=["GET"])
def api_get_nurses():
    email, h, err = _require_admin()
    if err: return err
    htok = h["token"]
    with _lock:
        result = []
        for nid, n in NURSES.items():
            if n["hospital_token"] != htok: continue
            entry = {k:v for k,v in n.items() if k != "password_hash"}
            # Resolve handover_to name
            if n.get("handover_to"):
                recv = NURSES.get(n["handover_to"])
                entry["handover_to_name"] = recv["name"] if recv else None
            result.append(entry)
    result.sort(key=lambda x: x["name"])
    return jsonify(result)

@app.route("/api/nurses/<nurse_id>", methods=["PATCH"])
def api_update_nurse(nurse_id):
    email, h, err = _require_admin()
    if err: return err
    data = request.get_json() or {}
    with _lock:
        n = NURSES.get(nurse_id)
        if not n or n["hospital_token"] != h["token"]:
            return jsonify({"error":"Nurse not found"}), 404
        if "status"        in data: n["status"]        = data["status"]
        if "assigned_beds" in data: n["assigned_beds"] = data["assigned_beds"]
    return jsonify({"ok":True})

@app.route("/api/nurses/<nurse_id>", methods=["DELETE"])
def api_delete_nurse(nurse_id):
    email, h, err = _require_admin()
    if err: return err
    with _lock:
        n = NURSES.pop(nurse_id, None)
        if not n or n["hospital_token"] != h["token"]:
            return jsonify({"error":"Not found"}), 404
        NURSE_TOKENS.pop(n["token"], None)
        NURSE_PINS.get(h["token"],{}).pop(n["pin"], None)
    return jsonify({"ok":True})

@app.route("/api/nurses/assign", methods=["POST"])
def api_assign_beds():
    """Admin assigns beds to a nurse."""
    email, h, err = _require_admin()
    if err: return err
    data = request.get_json() or {}
    nurse_id = data.get("nurse_id")
    beds_list = data.get("beds", [])
    with _lock:
        n = NURSES.get(nurse_id)
        if not n or n["hospital_token"] != h["token"]:
            return jsonify({"error":"Nurse not found"}), 404
        n["assigned_beds"] = beds_list
    return jsonify({"ok":True})


# ═══════════════════════════════════════════════════════════
#  HANDOVER SYSTEM
# ═══════════════════════════════════════════════════════════

@app.route("/api/handover/initiate", methods=["POST"])
def api_handover_initiate():
    """
    Nurse initiates a handover to another nurse.
    Body: { from_pin, to_pin, beds (optional — defaults to all assigned) }
    Auth: Admin token (on behalf) OR nurse's own token
    """
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    data = request.get_json() or {}

    if role == "nurse":
        htok      = e["hospital_token"]
        from_nid  = eid
        from_nurse = e
    else:
        htok = e["token"]
        from_pin = data.get("from_pin","")
        from_nid = NURSE_PINS.get(htok,{}).get(from_pin)
        if not from_nid: return jsonify({"error":"Invalid FROM pin"}), 400
        from_nurse = NURSES.get(from_nid)

    to_pin = data.get("to_pin","")
    with _lock:
        to_nid = NURSE_PINS.get(htok,{}).get(to_pin)
    if not to_nid: return jsonify({"error":"Invalid TO pin — nurse not found"}), 400
    if to_nid == from_nid: return jsonify({"error":"Cannot hand over to yourself"}), 400

    with _lock:
        to_nurse = NURSES.get(to_nid)
        if not to_nurse: return jsonify({"error":"Receiving nurse not found"}), 404
        beds_to_transfer = data.get("beds") or list(from_nurse.get("assigned_beds",[]))
        from_nurse["handover_to"] = to_nid
        from_nurse["status"]      = data.get("from_status","busy")
        # Add beds to receiving nurse (don't remove from source yet — for audit)
        for b in beds_to_transfer:
            if b not in to_nurse["assigned_beds"]:
                to_nurse["assigned_beds"].append(b)
        # Log it
        log_entry = {
            "id":           secrets.token_hex(6),
            "timestamp":    _now(),
            "from_nurse":   from_nurse["name"],
            "from_nid":     from_nid,
            "to_nurse":     to_nurse["name"],
            "to_nid":       to_nid,
            "beds":         beds_to_transfer,
            "status":       "active",
            "resolved_at":  None,
        }
        if htok not in HANDOVER_LOG: HANDOVER_LOG[htok] = []
        HANDOVER_LOG[htok].append(log_entry)

    print(f"[HANDOVER] {from_nurse['name']} → {to_nurse['name']} | beds: {beds_to_transfer}")
    return jsonify({"ok":True,"to_nurse":to_nurse["name"],"beds":beds_to_transfer,
                    "log_id":log_entry["id"]})

@app.route("/api/handover/resolve", methods=["POST"])
def api_handover_resolve():
    """Nurse returns — takes back their beds."""
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    data = request.get_json() or {}

    if role == "nurse":
        htok     = e["hospital_token"]
        from_nid = eid
        nurse    = e
    else:
        htok     = e["token"]
        pin      = data.get("pin","")
        from_nid = NURSE_PINS.get(htok,{}).get(pin)
        if not from_nid: return jsonify({"error":"Invalid pin"}), 400
        nurse    = NURSES.get(from_nid)

    with _lock:
        to_nid = nurse.get("handover_to")
        if not to_nid: return jsonify({"error":"No active handover"}), 400
        to_nurse = NURSES.get(to_nid)
        beds     = list(nurse.get("assigned_beds",[]))
        # Remove beds from receiving nurse
        if to_nurse:
            to_nurse["assigned_beds"] = [b for b in to_nurse.get("assigned_beds",[]) if b not in beds]
        nurse["handover_to"] = None
        nurse["status"]      = "available"
        # Mark log entry resolved
        for entry in reversed(HANDOVER_LOG.get(htok,[])):
            if entry["from_nid"] == from_nid and entry["status"] == "active":
                entry["status"]      = "resolved"
                entry["resolved_at"] = _now()
                break

    return jsonify({"ok":True,"beds_returned":beds})

@app.route("/api/handover/log", methods=["GET"])
def api_handover_log():
    email, h, err = _require_admin()
    if err: return err
    with _lock:
        log = list(reversed(HANDOVER_LOG.get(h["token"],[])))
    return jsonify(log[-50:])


# ═══════════════════════════════════════════════════════════
#  SENSOR DATA  (ESP32 → Server)
# ═══════════════════════════════════════════════════════════

@app.route("/api/update", methods=["POST"])
def api_update():
    data = request.get_json()
    if not data: return jsonify({"error":"No body"}), 400

    tok = data.get("token")
    _, h = _validate_admin(tok)
    if not h: return jsonify({"error":"Invalid token"}), 401

    for f in ["bed_id","ward","weight_grams","pct_remaining","status"]:
        if f not in data: return jsonify({"error":f"Missing: {f}"}), 400

    bed_id = data["bed_id"].upper()
    w      = round(float(data["weight_grams"]), 1)
    pct    = round(float(data["pct_remaining"]), 1)

    with _lock:
        existing = BEDS[tok].get(bed_id, {})
        bed_cfg  = existing.get("bed_settings", {
            "full_bag_weight_g": h["settings"]["bag_weight_g"],
            "threshold_low":     h["settings"]["threshold_low"],
            "threshold_crit":    h["settings"]["threshold_crit"],
            "use_custom": False,
        })
        tl = bed_cfg.get("threshold_low",  h["settings"]["threshold_low"])
        tc = bed_cfg.get("threshold_crit", h["settings"]["threshold_crit"])
        fw = bed_cfg.get("full_bag_weight_g", h["settings"]["bag_weight_g"])

        # Recalculate pct using per-bed bag weight
        pct = round((w / fw) * 100, 1) if fw > 0 else pct
        if pct > 100: pct = 100.0
        if pct < 0:   pct = 0.0

        # Determine status
        if pct > tl:   st = "OK"
        elif pct > tc: st = "LOW"
        else:          st = "CRITICAL"

        # Detect bag replacement: weight jumped up significantly from last known
        old_w = existing.get("weight_grams", -1)
        bag_replaced = (old_w >= 0 and w > old_w + 80)

        # Persistent alert logic
        active_alert = ACTIVE_ALERTS.get(tok,{}).get(bed_id)

        if st in ("LOW","CRITICAL"):
            if not active_alert or active_alert.get("resolved"):
                _set_active_alert(tok, bed_id, pct, st)
        elif bag_replaced and active_alert and not active_alert.get("resolved"):
            _resolve_alert(tok, bed_id, "bag_replaced")

        entry = {
            "bed_id": bed_id, "ward": data["ward"],
            "weight_grams": w, "pct_remaining": pct,
            "status": st, "last_seen": _now(),
            "online": True, "acknowledged": False,
            "bed_settings": bed_cfg,
            "active_alert": ACTIVE_ALERTS.get(tok,{}).get(bed_id),
        }
        BEDS[tok][bed_id] = entry

        hist = HISTORY[tok].setdefault(bed_id,[])
        hist.append({"t":_now_str(),"w":w,"pct":pct})
        if len(hist) > 60: hist.pop(0)

    if st in ("LOW","CRITICAL"):
        print(f"[ALERT] {h['hospital_name']} | {data['ward']} | {bed_id} — {pct:.1f}% — {st}")

    return jsonify({"ok":True,"pct":pct,"status":st}), 200


# ═══════════════════════════════════════════════════════════
#  DASHBOARD DATA
# ═══════════════════════════════════════════════════════════

@app.route("/api/beds", methods=["GET"])
def api_beds():
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    if role == "admin": htok = e["token"]
    else:               htok = e["hospital_token"]

    now = datetime.now()
    with _lock:
        raw = list(BEDS.get(htok,{}).values())
        # Attach active alerts
        alerts = ACTIVE_ALERTS.get(htok,{})
        nurses_snapshot = {nid:{k:v for k,v in n.items() if k!="password_hash"}
                           for nid,n in NURSES.items() if n["hospital_token"]==htok}

    result = []
    for bed in raw:
        b = dict(bed)
        try:
            last = datetime.fromisoformat(b["last_seen"])
            b["online"] = (now - last).total_seconds() < 15
        except: b["online"] = False

        b["active_alert"] = alerts.get(b["bed_id"])
        # Find assigned nurse
        anid, anurse = _get_assigned_nurse(htok, b["bed_id"])
        b["assigned_nurse"] = anurse["name"] if anurse else None
        b["assigned_nurse_id"] = anid
        b["assigned_nurse_status"] = anurse["status"] if anurse else None
        result.append(b)

    priority = {"CRITICAL":0,"LOW":1,"OK":2,"BAG_REPLACED":3,"ONLINE":4}
    result.sort(key=lambda x: priority.get(x.get("status",""),99))
    return jsonify(result)

@app.route("/api/beds/<bed_id>/settings", methods=["POST"])
def api_bed_settings(bed_id):
    """Update per-bed bag weight and thresholds."""
    email, h, err = _require_admin()
    if err: return err
    data = request.get_json() or {}
    bed_id = bed_id.upper()
    with _lock:
        bed = BEDS.get(h["token"],{}).get(bed_id)
        if not bed: return jsonify({"error":"Bed not found"}), 404
        cfg = bed.setdefault("bed_settings",{})
        if "full_bag_weight_g" in data: cfg["full_bag_weight_g"] = int(data["full_bag_weight_g"])
        if "threshold_low"     in data: cfg["threshold_low"]     = int(data["threshold_low"])
        if "threshold_crit"    in data: cfg["threshold_crit"]    = int(data["threshold_crit"])
        if "use_custom"        in data: cfg["use_custom"]        = bool(data["use_custom"])
    return jsonify({"ok":True,"bed_id":bed_id,"settings":cfg})

@app.route("/api/beds/<bed_id>/confirm_change", methods=["POST"])
def api_confirm_change(bed_id):
    """
    Nurse manually confirms bag has been changed.
    Requires nurse PIN for security.
    """
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    if role == "admin": htok = e["token"]
    else:               htok = e["hospital_token"]

    data = request.get_json() or {}
    pin  = data.get("pin","")
    bed_id = bed_id.upper()

    # Verify PIN belongs to assigned nurse or any nurse in this hospital
    with _lock:
        nid  = NURSE_PINS.get(htok,{}).get(pin)
        nurse = NURSES.get(nid) if nid else None
        if not nurse and role != "admin":
            return jsonify({"error":"Invalid PIN"}), 400

        alert = ACTIVE_ALERTS.get(htok,{}).get(bed_id)
        if not alert: return jsonify({"error":"No active alert for this bed"}), 404
        if alert.get("resolved"): return jsonify({"error":"Alert already resolved"}), 400

        alert["resolved"]     = True
        alert["resolved_at"]  = _now()
        alert["resolve_reason"] = "nurse_confirmed"
        alert["acked_by"]     = nurse["name"] if nurse else "admin"

        # Update bed status
        bed = BEDS.get(htok,{}).get(bed_id)
        if bed: bed["acknowledged"] = True

    print(f"[BAG CHANGE] {bed_id} confirmed by {alert['acked_by']}")
    return jsonify({"ok":True,"resolved_by":alert["acked_by"]})

@app.route("/api/history/<bed_id>", methods=["GET"])
def api_history(bed_id):
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    htok = e["token"] if role=="admin" else e["hospital_token"]
    with _lock:
        data = list(HISTORY.get(htok,{}).get(bed_id.upper(),[]))
    return jsonify(data)

@app.route("/api/acknowledge", methods=["POST"])
def api_acknowledge():
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    htok  = e["token"] if role=="admin" else e["hospital_token"]
    data  = request.get_json() or {}
    bid   = (data.get("bed_id","")).upper()
    with _lock:
        bed = BEDS.get(htok,{}).get(bid)
        if bed:
            bed["acknowledged"] = True
            return jsonify({"ok":True})
    return jsonify({"error":"Not found"}), 404

@app.route("/api/active_alerts", methods=["GET"])
def api_active_alerts():
    eid, e, role = _get_auth()
    if not e: return jsonify({"error":"Unauthorized"}), 401
    htok = e["token"] if role=="admin" else e["hospital_token"]
    with _lock:
        alerts = [v for v in ACTIVE_ALERTS.get(htok,{}).values() if not v.get("resolved")]
    return jsonify(alerts)

@app.route("/api/settings", methods=["POST"])
def api_settings():
    email, h, err = _require_admin()
    if err: return err
    data = request.get_json() or {}
    with _lock:
        for f in ["hospital_name","city","phone","facility_type"]:
            if f in data: HOSPITALS[email][f] = data[f]
        for f in ["threshold_low","threshold_crit","bag_weight_g"]:
            if f in data: HOSPITALS[email]["settings"][f] = data[f]
    return jsonify({"ok":True})

@app.route("/api/device/register", methods=["POST"])
def api_device_register():
    email, h, err = _require_admin()
    if err: return err
    data   = request.get_json() or {}
    bed_id = (data.get("bed_id","")).upper()
    ward   = data.get("ward","")
    if not bed_id: return jsonify({"error":"bed_id required"}), 400
    with _lock:
        reg = DEVICE_REGISTRY.setdefault(h["token"],[])
        if not any(d["bed_id"]==bed_id for d in reg):
            reg.append({"bed_id":bed_id,"ward":ward,"notes":data.get("notes",""),"added":_now()})
    return jsonify({"ok":True,"bed_id":bed_id})


# ═══════════════════════════════════════════════════════════
#  WATCHDOG
# ═══════════════════════════════════════════════════════════

def _watchdog():
    while True:
        time.sleep(5)
        now = datetime.now()
        with _lock:
            for tok, hbeds in BEDS.items():
                for bid, bed in hbeds.items():
                    try:
                        last = datetime.fromisoformat(bed["last_seen"])
                        if (now-last).total_seconds() > 30 and bed.get("online"):
                            bed["online"] = False
                    except: pass


# ═══════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    _seed()
    threading.Thread(target=_watchdog, daemon=True).start()

    # allow overriding the port via environment or CLI argument
    import argparse, os
    parser = argparse.ArgumentParser(description="Run DropSafe backend")
    parser.add_argument("--port", type=int, default=None,
                        help="port to listen on (defaults to $PORT or 5000)")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"),
                        help="host to bind to")
    args = parser.parse_args()
    port = args.port or int(os.environ.get("PORT", 5000))

    print("\n" + "="*55)
    print("  DropSafe Server v3 — The Byte Club")
    print(f"  http://localhost:{port}")
    print("="*55)
    print("\n  ADMIN LOGIN:")
    print("  demo@cityhospital.com   / demo1234")
    print("  admin@ramaimc.in        / admin1234")
    print("\n  NURSE LOGIN (City General):")
    print("  priya@cityhospital.com  / nurse123  PIN: 11111")
    print("  anita@cityhospital.com  / nurse123  PIN: 22222")
    print("="*55+"\n")
    app.run(host=args.host, port=port, debug=True, use_reloader=False)
