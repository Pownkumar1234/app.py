# app.py
# CitiZen AI - Smart City Complaint Platform (original implementation)
# Author: generated for you (use / modify as needed)
# Usage: pip install streamlit pillow pydeck pandas sqlalchemy
#        streamlit run app.py

import streamlit as st
from PIL import Image, ExifTags
import io, os, hashlib, base64, sqlite3, time
import pandas as pd
import pydeck as pdk
from datetime import datetime

# ---------- CONFIG ----------
OWNER_NAME = "pownkumar"   # shown in footer/branding (change if you wish)
DB_PATH = "complaints.db"  # SQLite file stored next to app
MAP_CENTER = [13.0827, 80.2707]  # default map center (Chennai example) - change as needed

# ---------- DB utilities ----------
def init_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS complaints (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_email TEXT,
                   created_at INTEGER,
                   description TEXT,
                   lat REAL,
                   lon REAL,
                   image BLOB,
                   filename TEXT,
                   ai_label TEXT,
                   ai_confidence REAL,
                   status TEXT
                 )""")
    conn.commit()
    return conn

conn = init_db()

def save_complaint(user_email, description, lat, lon, image_bytes, filename, ai_label, ai_confidence):
    cur = conn.cursor()
    created_at = int(time.time())
    cur.execute("INSERT INTO complaints (user_email, created_at, description, lat, lon, image, filename, ai_label, ai_confidence, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_email, created_at, description, lat, lon, image_bytes, filename, ai_label, ai_confidence, "pending"))
    conn.commit()
    return cur.lastrowid

def get_complaints(status=None, limit=200):
    cur = conn.cursor()
    if status:
        cur.execute("SELECT id, user_email, created_at, description, lat, lon, filename, ai_label, ai_confidence, status FROM complaints WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status,limit))
    else:
        cur.execute("SELECT id, user_email, created_at, description, lat, lon, filename, ai_label, ai_confidence, status FROM complaints ORDER BY created_at DESC LIMIT ?", (limit,))
    rows = cur.fetchall()
    cols = ["id","user_email","created_at","description","lat","lon","filename","ai_label","ai_confidence","status"]
    return pd.DataFrame(rows, columns=cols)

def mark_resolved(cid):
    cur = conn.cursor()
    cur.execute("UPDATE complaints SET status = 'resolved' WHERE id = ?", (cid,))
    conn.commit()

def get_image_bytes(cid):
    cur = conn.cursor()
    cur.execute("SELECT image FROM complaints WHERE id = ?", (cid,))
    row = cur.fetchone()
    return row[0] if row else None

# ---------- AI stub classifier ----------
def ai_classify_image(image_bytes):
    """
    Deterministic pseudo-classifier:
    - Uses a hash of the bytes to pick a label and confidence.
    This keeps behavior deterministic without external models.
    """
    labels = ["Overflowing Waste", "Pothole / Road Damage", "Water Leak", "Illegal Dumping", "Fallen Tree", "Street Light Fault"]
    h = hashlib.sha256(image_bytes).hexdigest()
    idx = int(h[:8], 16) % len(labels)
    confidence = 0.6 + (int(h[8:12], 16) % 40) / 100.0  # 0.60 .. 0.99
    return labels[idx], round(confidence, 2)

# ---------- EXIF gps helper ----------
def extract_gps_from_exif(img: Image.Image):
    try:
        exif = img._getexif()
        if not exif:
            return None
        # map EXIF tags to names
        exif_map = { ExifTags.TAGS[k]: v for k,v in exif.items() if k in ExifTags.TAGS }
        gps_info = exif_map.get("GPSInfo")
        if not gps_info:
            return None
        # GPS parsing helpers
        def _convert_to_degrees(value):
            d = value[0][0] / value[0][1]
            m = value[1][0] / value[1][1]
            s = value[2][0] / value[2][1]
            return d + (m / 60.0) + (s / 3600.0)
        lat = _convert_to_degrees(gps_info[2])
        if gps_info[1] in ['S', 's']:
            lat = -lat
        lon = _convert_to_degrees(gps_info[4])
        if gps_info[3] in ['W', 'w']:
            lon = -lon
        return lat, lon
    except Exception:
        return None

# ---------- UI ----------

st.set_page_config(page_title="CitiZen AI — Smart City", layout="wide", initial_sidebar_state="auto")

# Sidebar: small login (demo)
with st.sidebar:
    st.image("https://raw.githubusercontent.com/streamlit/example-data/master/hello/me.jpg", width=80)
    st.markdown("## CitiZen AI")
    st.info("Demo login (no real auth). Enter your email and password to continue.")
    user_email = st.text_input("Email", value=st.session_state.get("user_email",""))
    user_pass = st.text_input("Password", type="password")
    if st.button("Login"):
        # very basic: persist session
        if "@" in user_email and len(user_pass) >= 3:
            st.session_state["user_email"] = user_email
            st.success(f"Signed in as {user_email}")
        else:
            st.error("Enter a valid email and password (demo).")
    if st.button("Logout"):
        st.session_state.pop("user_email", None)
        st.success("Logged out")

st.markdown("<style> .stButton>button { cursor: pointer; } </style>", unsafe_allow_html=True)

# Top header
col1, col2 = st.columns([3,1])
with col1:
    st.title("CitiZen AI — Smart City Complaint Platform")
    st.write("Report issues by photo, location and description. AI classifies & prioritizes — officers receive assignments.")
with col2:
    if "user_email" in st.session_state:
        st.markdown(f"**Signed in:** {st.session_state['user_email']}")
    else:
        st.markdown("**Not signed in**")

st.markdown("---")

# Tabs: Submit | Dashboard | Officer
tab = st.tabs(["Submit Issue", "Dashboard", "Officer Queue"])[0]  # we'll override below

tabs = st.tabs(["Submit Issue", "Dashboard", "Officer Queue"])
submit_tab, dashboard_tab, officer_tab = tabs

# ---------- Submit Issue ----------
with submit_tab:
    st.header("Submit an issue")
    if "user_email" not in st.session_state:
        st.warning("Please sign in via the left sidebar to submit an issue (demo auth).")
    else:
        with st.form("issue_form", clear_on_submit=False):
            uploaded = st.file_uploader("Upload photo (optional, recommended)", type=["jpg","jpeg","png"])
            desc = st.text_area("Brief description", placeholder="e.g., Water leaking from main pipe near Market X")
            use_map = st.checkbox("Set location manually on map", value=False)
            manual_lat = None
            manual_lon = None
            if use_map:
                st.info("Click map to select location")
                # show a simple map (pydeck) and capture last-click via st.map (no click event), so we ask for manual entry
                manual_lat = st.number_input("Latitude", value=float(MAP_CENTER[0]), format="%.6f")
                manual_lon = st.number_input("Longitude", value=float(MAP_CENTER[1]), format="%.6f")
            submitted = st.form_submit_button("Submit Issue")
            if submitted:
                # prepare image bytes
                img_bytes = None
                filename = None
                lat, lon = (None, None)
                if uploaded:
                    img_bytes = uploaded.getvalue()
                    filename = uploaded.name
                    # try EXIF GPS
                    try:
                        img = Image.open(io.BytesIO(img_bytes))
                        gps = extract_gps_from_exif(img)
                        if gps:
                            lat, lon = gps
                    except Exception:
                        gps = None
                if use_map and manual_lat and manual_lon:
                    lat, lon = float(manual_lat), float(manual_lon)
                # fallback: if no location, use map center
                if lat is None or lon is None:
                    lat, lon = MAP_CENTER
                # run AI classifier stub if image exists, else classify by description keywords
                if img_bytes:
                    ai_label, ai_conf = ai_classify_image(img_bytes)
                else:
                    # simple keyword classifier on desc
                    txt = (desc or "").lower()
                    if "water" in txt: ai_label, ai_conf = "Water Leak", 0.82
                    elif "pothole" in txt or "road" in txt: ai_label, ai_conf = "Pothole / Road Damage", 0.78
                    elif "dump" in txt or "trash" in txt: ai_label, ai_conf = "Overflowing Waste", 0.75
                    else: ai_label, ai_conf = "General", 0.65
                # save
                save_complaint(st.session_state["user_email"], desc, lat, lon, img_bytes, filename or "", ai_label, ai_conf)
                st.success(f"Issue submitted — AI: {ai_label} ({int(ai_conf*100)}%)")
                st.balloons()

# ---------- Dashboard ----------
with dashboard_tab:
    st.header("City Dashboard")
    st.subheader("Quick metrics")
    df_all = get_complaints(limit=500)
    total = len(df_all)
    pending = (df_all['status']=='pending').sum()
    resolved = (df_all['status']=='resolved').sum()
    col_a, col_b, col_c = st.columns(3)
    col_a.metric("Total Reports", total)
    col_b.metric("Pending", pending)
    col_c.metric("Resolved", resolved)
    st.markdown("---")
    st.subheader("Live map of complaints")
    # build pydeck map of pending complaints
    df_map = df_all.copy()
    # drop rows without coords
    df_map = df_map.dropna(subset=['lat','lon'])
    if not df_map.empty:
        df_map['color'] = df_map['ai_label'].apply(lambda x: [230,50,50] if "Pothole" in x or "Road" in x else ([250,180,0] if "Water" in x else [16,185,129]))
        layer = pdk.Layer(
            "ScatterplotLayer",
            data=df_map,
            get_position='[lon, lat]',
            get_color='color',
            get_radius=100,
            pickable=True
        )
        view = pdk.ViewState(latitude=MAP_CENTER[0], longitude=MAP_CENTER[1], zoom=11, pitch=0)
        st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, tooltip={"text":"{ai_label}\n{description}"}))
    else:
        st.info("No complaints with geo coordinates yet. Submit an issue to see it here.")
    st.markdown("---")
    st.subheader("Recent reports")
    st.dataframe(df_all[['id','created_at','user_email','description','ai_label','ai_confidence','status']].assign(created_at=lambda d: d['created_at'].apply(lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S"))))

# ---------- Officer Queue ----------
with officer_tab:
    st.header("Officer Queue")
    st.write("Authorized officers can view, inspect, and resolve complaints.")
    df_pending = get_complaints(limit=500)
    if df_pending.empty:
        st.info("No complaints yet.")
    else:
        for idx, row in df_pending.iterrows():
            st.markdown(f"#### #{row['id']} — {row['ai_label']} — <small>{row['status']}</small>", unsafe_allow_html=True)
            st.write(f"**From:** {row['user_email']}  •  **When:** {datetime.fromtimestamp(row['created_at']).strftime('%Y-%m-%d %H:%M:%S')}")
            st.write(row['description'])
            # show image if exists
            img_bytes = get_image_bytes(row['id'])
            if img_bytes:
                try:
                    st.image(Image.open(io.BytesIO(img_bytes)), width=420)
                except Exception:
                    st.write("Image could not be displayed.")
            st.write(f"AI: **{row['ai_label']}** ({int(row['ai_confidence']*100)}% confidence)")
            cols = st.columns([1,1,1])
            if cols[0].button("Mark Resolved", key=f"res_{row['id']}"):
                mark_resolved(row['id'])
                st.experimental_rerun()
            if cols[1].button("View Location", key=f"loc_{row['id']}"):
                st.map(pd.DataFrame({"lat":[row['lat'] or MAP_CENTER[0]], "lon":[row['lon'] or MAP_CENTER[1]]}))
            if cols[2].button("Download Image", key=f"dl_{row['id']}"):
                if img_bytes:
                    b64 = base64.b64encode(img_bytes).decode()
                    href = f'<a href="data:file/octet-stream;base64,{b64}" download="{row["filename"] or f"complaint_{row["id"]}.jpg"}">Download</a>'
                    st.markdown(href, unsafe_allow_html=True)

st.markdown("---")
st.markdown(f"Built with ❤️ by **{OWNER_NAME}** — Demo platform (AI = stub).")

# End of file
