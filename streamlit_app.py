
import os
import sqlite3
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, date

# ==================================================
# NEUROTRADE AI 5.0
# AUTOMATED PAPER TRADING - NO REAL ORDERS
# ==================================================

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

DB = "neurotrade.db"
START_CAPITAL = 10000.0
DAILY_LIMIT = 50.0
MAX_TRADES = 5

STOCKS = {
    "Apple": ("AAPL", "USD"),
    "NVIDIA": ("NVDA", "USD"),
    "Microsoft": ("MSFT", "USD"),
    "Amazon": ("AMZN", "USD"),
    "Alphabet": ("GOOGL", "USD"),
    "Meta": ("META", "USD"),
    "SAP": ("SAP:XETR", "EUR"),
    "Siemens": ("SIE:XETR", "EUR"),
    "Allianz": ("ALV:XETR", "EUR"),
    "Deutsche Telekom": ("DTE:XETR", "EUR"),
    "Mercedes-Benz": ("MBG:XETR", "EUR")
}

# ---------------- DESIGN ----------------

st.markdown("""
<style>
.stApp {background:#ffffff;color:#172033}
[data-testid="stSidebar"] {background:#f3f6fb}
[data-testid="stMetric"] {
    background:#f3f6fb;
    border:1px solid #e1e8f0;
    padding:15px;
    border-radius:12px;
}
h1,h2,h3,p,label {color:#172033}
.stButton button {
    background:#1769e0;
    color:white;
    border-radius:8px;
}
</style>
""", unsafe_allow_html=True)

# ---------------- API ----------------

try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

# ---------------- DATABASE ----------------

def connect():
    return sqlite3.connect(DB, timeout=20)

def init_db():
    with connect() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS account(
            id INTEGER PRIMARY KEY,
            balance REAL NOT NULL
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS position(
            id INTEGER PRIMARY KEY CHECK(id=1),
            symbol TEXT,
            name TEXT,
            currency TEXT,
            quantity REAL,
            entry REAL,
            entry_fx REAL,
            stop REAL,
            target REAL,
            opened TEXT
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS trades(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            name TEXT,
            entry REAL,
            exit REAL,
            quantity REAL,
            pnl REAL,
            reason TEXT,
            opened TEXT,
            closed TEXT
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS settings(
            id INTEGER PRIMARY KEY,
            last_candle TEXT,
            trading_date TEXT,
            daily_trades INTEGER
        )
        """)

        con.execute(
            "INSERT OR IGNORE INTO account VALUES(1,?)",
            (START_CAPITAL,)
        )

        con.execute("""
        INSERT OR IGNORE INTO settings
        VALUES(1,'',?,0)
        """, (str(date.today()),))

init_db()

def balance():
    with connect() as con:
        return float(con.execute(
            "SELECT balance FROM account WHERE id=1"
        ).fetchone()[0])

def save_balance(value):
    with connect() as con:
        con.execute(
            "UPDATE account SET balance=? WHERE id=1",
            (value,)
        )

def position():
    with connect() as con:
        row = con.execute(
            "SELECT symbol,name,currency,quantity,entry,"
            "entry_fx,stop,target,opened FROM position WHERE id=1"
        ).fetchone()

    if not row:
        return None

    keys = [
        "symbol","name","currency","quantity",
        "entry","entry_fx","stop","target","opened"
    ]
    return dict(zip(keys,row))

def history():
    with connect() as con:
        rows = con.execute("""
        SELECT symbol,name,entry,exit,quantity,pnl,
               reason,opened,closed
        FROM trades ORDER BY id DESC
        """).fetchall()

    return pd.DataFrame(rows,columns=[
        "Symbol","Aktie","Einstieg","Ausstieg",
        "Stück","Ergebnis EUR","Grund","Eröffnet","Geschlossen"
    ])

def settings():
    with connect() as con:
        row = con.execute(
            "SELECT last_candle,trading_date,daily_trades "
            "FROM settings WHERE id=1"
        ).fetchone()

    return row

def update_settings(candle=None, trades=None):
    old_candle, old_date, old_trades = settings()

    if old_date != str(date.today()):
        old_trades = 0

    with connect() as con:
        con.execute("""
        UPDATE settings
        SET last_candle=?, trading_date=?, daily_trades=?
        WHERE id=1
        """, (
            candle if candle is not None else old_candle,
            str(date.today()),
            trades if trades is not None else old_trades
        ))

def daily_stats():
    with connect() as con:
        row = con.execute("""
        SELECT COALESCE(SUM(pnl),0),COUNT(*)
        FROM trades
        WHERE substr(closed,1,10)=?
        """,(str(date.today()),)).fetchone()

    return float(row[0]),int(row[1])

# ---------------- MARKET DATA ----------------

@st.cache_data(ttl=60)
def market_data(symbol,interval,key):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol":symbol,
            "interval":interval,
            "outputsize":200,
            "apikey":key
        },
        timeout=20
    )
    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(result.get("message","Keine Marktdaten."))

    df = pd.DataFrame(result["values"])

    for col in ["open","high","low","close","volume"]:
        if col not in df:
            df[col] = 0
        df[col] = pd.to_numeric(df[col],errors="coerce")

    df["datetime"] = pd.to_datetime(df["datetime"])

    return (
        df.sort_values("datetime")
        .dropna(subset=["close"])
        .reset_index(drop=True)
    )

@st.cache_data(ttl=300)
def exchange_rate(key):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol":"EUR/USD",
            "interval":"1day",
            "outputsize":2,
            "apikey":key
        },
        timeout=20
    )
    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError("EUR/USD-Wechselkurs nicht verfügbar.")

    rate = float(result["values"][0]["close"])

    if rate <= 0:
        raise ValueError("Ungültiger Wechselkurs.")

    return rate

# ---------------- INDICATORS ----------------

def indicators(df):
    df = df.copy()

    df["EMA9"] = df.close.ewm(span=9,adjust=False).mean()
    df["EMA21"] = df.close.ewm(span=21,adjust=False).mean()

    typical = (df.high + df.low + df.close)/3
    session = df.datetime.dt.date

    volume_sum = df.volume.groupby(session).cumsum()
    value_sum = (typical*df.volume).groupby(session).cumsum()

    df["VWAP"] = (
        value_sum / volume_sum.replace(0,float("nan"))
    )

    df["Momentum"] = df.close.pct_change(5)*100

    return df

def signal(row):
    if pd.isna(row.VWAP) or pd.isna(row.Momentum):
        return "WAIT"

    if (
        row.EMA9 > row.EMA21
        and row.close > row.VWAP
        and row.Momentum > 0
    ):
        return "BUY"

    if (
        row.EMA9 < row.EMA21
        and row.close < row.VWAP
        and row.Momentum < 0
    ):
        return "SELL"

    return "WAIT"

# ---------------- TRADING ENGINE ----------------

def open_trade(name,symbol,currency,price,fx,risk,stop_pct,target_pct):
    if position():
        return False

    daily_pnl,closed_today = daily_stats()

    if daily_pnl <= -DAILY_LIMIT:
        return False

    last_candle,_,trades_today = settings()

    if trades_today >= MAX_TRADES:
        return False

    capital = balance()

    risk_eur = capital*risk/100

    stop_distance = price*stop_pct/100

    stop_risk_eur = (
        stop_distance if currency=="EUR"
        else stop_distance/fx
    )

    if stop_risk_eur <= 0:
        return False

    qty_risk = risk_eur/stop_risk_eur

    share_value_eur = (
        price if currency=="EUR"
        else price/fx
    )

    qty_capital = (capital*0.25)/share_value_eur

    quantity = min(qty_risk,qty_capital)

    if quantity <= 0:
        return False

    with connect() as con:
        con.execute("""
        INSERT OR REPLACE INTO position
        VALUES(1,?,?,?,?,?,?,?,?,?)
        """,(
            symbol,name,currency,quantity,price,fx,
            price*(1-stop_pct/100),
            price*(1+target_pct/100),
            datetime.now().isoformat()
        ))

    update_settings(trades=trades_today+1)
    return True

def close_trade(price,fx,reason):
    pos = position()
    if not pos:
        return

    # Convert entry and exit values separately into EUR
    entry_eur = (
        pos["entry"] if pos["currency"]=="EUR"
        else pos["entry"]/pos["entry_fx"]
    )

    exit_eur = (
        price if pos["currency"]=="EUR"
        else price/fx
    )

    pnl = (exit_eur-entry_eur)*pos["quantity"]

    with connect() as con:
        con.execute("""
        INSERT INTO trades
        (symbol,name,entry,exit,quantity,pnl,reason,opened,closed)
        VALUES(?,?,?,?,?,?,?,?,?)
        """,(
            pos["symbol"],pos["name"],pos["entry"],
            price,pos["quantity"],pnl,reason,
            pos["opened"],datetime.now().isoformat()
        ))

        con.execute("DELETE FROM position WHERE id=1")

    save_balance(balance()+pnl)

# ---------------- SIDEBAR ----------------

st.sidebar.title("⚙️ Einstellungen")

stock_name = st.sidebar.selectbox(
    "Aktie",list(STOCKS.keys())
)

symbol,currency = STOCKS[stock_name]

interval = st.sidebar.selectbox(
    "Intervall",["5min","15min","30min","1h"]
)

risk = st.sidebar.slider(
    "Risiko pro Trade (%)",0.1,1.0,0.5,0.1
)

stop_pct = st.sidebar.slider(
    "Stop-Loss (%)",0.5,3.0,1.0,0.5
)

target_pct = st.sidebar.slider(
    "Take-Profit (%)",0.5,6.0,2.0,0.5
)

# ---------------- HEADER ----------------

st.title("🧠 NEUROTRADE AI")
st.caption("Version 5.0 · Automated Paper Trading")

active = st.toggle(
    "Automatischen Trading-Bot aktivieren",
    value=st.session_state.get("bot_active",False)
)

st.session_state.bot_active = active

st.info(
    "Nur virtuelle Käufe und Verkäufe. "
    "Es werden keine echten Börsenorders gesendet."
)

# ---------------- MAIN DASHBOARD ----------------

@st.fragment(run_every="60s")
def dashboard():

    if not API_KEY:
        st.error("Twelve Data API-Key fehlt.")
        return

    try:
        df = market_data(symbol,interval,API_KEY)

        if len(df)<30:
            st.warning("Zu wenige Kursdaten.")
            return

        df = indicators(df)

        # Use the previous candle to avoid acting on an incomplete candle
        candle = df.iloc[-2]
        price = float(candle.close)
        candle_id = str(candle.datetime)
        current_signal = signal(candle)

        fx = 1.0
        pos = position()

        if currency=="USD" or (pos and pos["currency"]=="USD"):
            fx = exchange_rate(API_KEY)

        last_candle,_,trades_today = settings()

        # Only process a candle once
        if candle_id != last_candle:

            pos = position()

            if pos and pos["symbol"]==symbol:
                reason = None
                exit_price = None

                if float(candle.low)<=pos["stop"]:
                    reason = "Stop-Loss"
                    exit_price = pos["stop"]

                elif float(candle.high)>=pos["target"]:
                    reason = "Take-Profit"
                    exit_price = pos["target"]

                elif current_signal=="SELL":
                    reason = "Verkaufssignal"
                    exit_price = price

                if reason:
                    close_trade(exit_price,fx,reason)

            if (
                st.session_state.bot_active
                and current_signal=="BUY"
                and position() is None
            ):
                open_trade(
                    stock_name,symbol,currency,price,fx,
                    risk,stop_pct,target_pct
                )

            update_settings(candle=candle_id)

        # Dashboard
        capital = balance()
        daily_pnl,closed_today = daily_stats()

        a,b,c,d = st.columns(4)

        a.metric("Virtuelles Kapital",f"{capital:,.2f} €")
        b.metric("Tagesergebnis",f"{daily_pnl:+.2f} €")
        c.metric("Trades heute",f"{closed_today}/{MAX_TRADES}")
        d.metric("EUR/USD",f"{fx:.4f}")

        st.subheader(f"📊 {stock_name} ({symbol})")

        latest = df.iloc[-2]

        m1,m2,m3,m4 = st.columns(4)

        m1.metric("Kurs",f"{price:.2f} {currency}")
        m2.metric("EMA 9",f"{latest.EMA9:.2f}")
        m3.metric("EMA 21",f"{latest.EMA21:.2f}")
        m4.metric(
            "VWAP",
            f"{latest.VWAP:.2f}"
            if pd.notna(latest.VWAP) else "N/A"
        )

        if current_signal=="BUY":
            st.success("🟢 KAUFSIGNAL")
        elif current_signal=="SELL":
            st.error("🔴 VERKAUFSSIGNAL")
        else:
            st.warning("🟡 ABWARTEN")

        st.caption("Letzte abgeschlossene Kerze: "+candle_id)

        st.subheader("📈 Kursdiagramm")

        st.line_chart(
            df.set_index("datetime")[
                ["close","EMA9","EMA21","VWAP"]
            ],
            height=380
        )

        st.divider()
        st.subheader("Offene Position")

        pos = position()

        if pos:
            if pos["symbol"]==symbol:
                entry_eur = (
                    pos["entry"] if currency=="EUR"
                    else pos["entry"]/pos["entry_fx"]
                )

                current_eur = (
                    price if currency=="EUR"
                    else price/fx
                )

                unrealized = (
                    current_eur-entry_eur
                )*pos["quantity"]

                p1,p2,p3 = st.columns(3)
                p1.metric("Einstieg",f"{pos['entry']:.2f}")
                p2.metric("Stop-Loss",f"{pos['stop']:.2f}")
                p3.metric("Take-Profit",f"{pos['target']:.2f}")

                st.metric(
                    "Virtueller Gewinn / Verlust",
                    f"{unrealized:+.2f} €"
                )

                if st.button("Position manuell verkaufen"):
                    close_trade(price,fx,"Manueller Verkauf")
                    st.rerun()
            else:
                st.info(
                    f"Offene Position: {pos['name']} "
                    f"({pos['symbol']})."
                )
        else:
            st.info("Keine offene Position.")

        st.divider()
        st.subheader("📚 Trade-Historie")

        trades = history()

        if not trades.empty:
            st.dataframe(trades,use_container_width=True)
        else:
            st.info("Noch keine abgeschlossenen Trades.")

    except Exception as error:
        st.error(f"Fehler: {error}")

dashboard()

st.divider()

st.warning(
    "PAPER TRADING ONLY. Keine Echtgeldorders. "
    "Die App muss aktiv bleiben. Die SQLite-Datei wird "
    "lokal gespeichert und ist in einer kostenlosen "
    "Cloud-Umgebung nicht garantiert dauerhaft erhalten. "
    "Stop-Ausführungen werden anhand geladener Kerzen "
    "simuliert und können von realen Ausführungskursen abweichen."
)
