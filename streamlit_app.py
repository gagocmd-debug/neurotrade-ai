
import os
import sqlite3
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, date

# ==================================================
# NEUROTRADE AI 6.0
# Paper Trading only - no real broker orders
# ==================================================

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

DB_FILE = "neurotrade_v6.db"
START_CAPITAL = 10000.0
DAILY_LOSS_LIMIT = 50.0
MAX_TRADES_PER_DAY = 5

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
.stApp {
    background: #ffffff;
    color: #172033;
}
[data-testid="stSidebar"] {
    background: #f3f6fb;
    border-right: 1px solid #e3eaf2;
}
[data-testid="stMetric"] {
    background: #f3f6fb;
    border: 1px solid #e3eaf2;
    padding: 15px;
    border-radius: 12px;
}
h1, h2, h3, p, label {
    color: #172033;
}
.stButton button {
    background: #1769e0;
    color: white;
    border-radius: 8px;
    border: none;
    font-weight: 600;
}
</style>
""", unsafe_allow_html=True)

# ---------------- API KEY ----------------

try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

# ---------------- DATABASE ----------------

def connect():
    return sqlite3.connect(DB_FILE, timeout=20)

def init_db():
    with connect() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS account (
                id INTEGER PRIMARY KEY,
                balance REAL NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS position (
                id INTEGER PRIMARY KEY CHECK(id=1),
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                currency TEXT NOT NULL,
                quantity REAL NOT NULL,
                entry REAL NOT NULL,
                entry_fx REAL NOT NULL,
                stop REAL NOT NULL,
                target REAL NOT NULL,
                opened TEXT NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                name TEXT,
                entry REAL,
                exit REAL,
                quantity REAL,
                pnl_eur REAL,
                reason TEXT,
                opened TEXT,
                closed TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS bot_state (
                id INTEGER PRIMARY KEY CHECK(id=1),
                last_candle TEXT,
                trading_date TEXT,
                daily_entries INTEGER
            )
        """)

        con.execute("""
            INSERT OR IGNORE INTO account(id,balance)
            VALUES(1,?)
        """, (START_CAPITAL,))

        con.execute("""
            INSERT OR IGNORE INTO bot_state
            (id,last_candle,trading_date,daily_entries)
            VALUES(1,'',?,0)
        """, (str(date.today()),))

init_db()

# ---------------- DATABASE HELPERS ----------------

def get_balance():
    with connect() as con:
        row = con.execute(
            "SELECT balance FROM account WHERE id=1"
        ).fetchone()
    return float(row[0])

def save_balance(value):
    with connect() as con:
        con.execute(
            "UPDATE account SET balance=? WHERE id=1",
            (float(value),)
        )

def get_position():
    with connect() as con:
        row = con.execute("""
            SELECT symbol,name,currency,quantity,entry,
                   entry_fx,stop,target,opened
            FROM position WHERE id=1
        """).fetchone()

    if row is None:
        return None

    keys = [
        "symbol", "name", "currency", "quantity",
        "entry", "entry_fx", "stop", "target", "opened"
    ]
    return dict(zip(keys, row))

def get_bot_state():
    with connect() as con:
        row = con.execute("""
            SELECT last_candle,trading_date,daily_entries
            FROM bot_state WHERE id=1
        """).fetchone()

    last_candle, trading_date, entries = row

    if trading_date != str(date.today()):
        with connect() as con:
            con.execute("""
                UPDATE bot_state
                SET trading_date=?,daily_entries=0
                WHERE id=1
            """, (str(date.today()),))
        return last_candle, str(date.today()), 0

    return last_candle, trading_date, int(entries)

def save_bot_state(candle=None, entries=None):
    old_candle, _, old_entries = get_bot_state()

    with connect() as con:
        con.execute("""
            UPDATE bot_state
            SET last_candle=?,
                trading_date=?,
                daily_entries=?
            WHERE id=1
        """, (
            candle if candle is not None else old_candle,
            str(date.today()),
            entries if entries is not None else old_entries
        ))

def get_history():
    with connect() as con:
        rows = con.execute("""
            SELECT symbol,name,entry,exit,quantity,
                   pnl_eur,reason,opened,closed
            FROM trades ORDER BY id DESC
        """).fetchall()

    return pd.DataFrame(rows, columns=[
        "Symbol", "Aktie", "Einstieg", "Ausstieg",
        "Stück", "Ergebnis EUR", "Grund",
        "Eröffnet", "Geschlossen"
    ])

def get_daily_stats():
    with connect() as con:
        row = con.execute("""
            SELECT COALESCE(SUM(pnl_eur),0),COUNT(*)
            FROM trades
            WHERE substr(closed,1,10)=?
        """, (str(date.today()),)).fetchone()

    return float(row[0]), int(row[1])

# ---------------- TWELVE DATA ----------------

@st.cache_data(ttl=60)
def get_market_data(symbol, interval, key):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": 200,
            "apikey": key
        },
        timeout=20
    )
    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(
            result.get("message", "Keine Kursdaten erhalten.")
        )

    df = pd.DataFrame(result["values"])

    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = 0
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["datetime"] = pd.to_datetime(df["datetime"])

    return (
        df.sort_values("datetime")
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index(drop=True)
    )

@st.cache_data(ttl=300)
def get_eurusd(key):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": "EUR/USD",
            "interval": "1day",
            "outputsize": 2,
            "apikey": key
        },
        timeout=20
    )
    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(
            "EUR/USD nicht verfügbar: "
            + result.get("message", "")
        )

    rate = float(result["values"][0]["close"])

    if rate <= 0:
        raise ValueError("Ungültiger EUR/USD-Kurs.")

    return rate

# ---------------- INDICATORS ----------------

def calculate_indicators(df):
    df = df.copy()

    df["EMA9"] = df["close"].ewm(
        span=9, adjust=False
    ).mean()

    df["EMA21"] = df["close"].ewm(
        span=21, adjust=False
    ).mean()

    typical = (
        df["high"] + df["low"] + df["close"]
    ) / 3

    sessions = df["datetime"].dt.date

    volume_sum = df["volume"].groupby(sessions).cumsum()
    value_sum = (
        typical * df["volume"]
    ).groupby(sessions).cumsum()

    df["VWAP"] = (
        value_sum / volume_sum.replace(0, float("nan"))
    )

    df["Momentum"] = df["close"].pct_change(5) * 100

    return df

def get_signal(row):
    if pd.isna(row["VWAP"]) or pd.isna(row["Momentum"]):
        return "WAIT"

    if (
        row["EMA9"] > row["EMA21"]
        and row["close"] > row["VWAP"]
        and row["Momentum"] > 0
    ):
        return "BUY"

    if (
        row["EMA9"] < row["EMA21"]
        and row["close"] < row["VWAP"]
        and row["Momentum"] < 0
    ):
        return "SELL"

    return "WAIT"

# ---------------- PAPER TRADING ----------------

def open_position(
    name, symbol, currency, price, fx,
    risk_percent, stop_percent, target_percent
):
    if get_position() is not None:
        return False, "Es besteht bereits eine offene Position."

    daily_pnl, _ = get_daily_stats()
    _, _, daily_entries = get_bot_state()

    if daily_pnl <= -DAILY_LOSS_LIMIT:
        return False, "Tagesverlustlimit erreicht."

    if daily_entries >= MAX_TRADES_PER_DAY:
        return False, "Tageslimit für neue Trades erreicht."

    capital = get_balance()

    price_eur = price if currency == "EUR" else price / fx
    stop_distance = price * stop_percent / 100
    stop_risk_eur = (
        stop_distance if currency == "EUR"
        else stop_distance / fx
    )

    if price_eur <= 0 or stop_risk_eur <= 0:
        return False, "Ungültige Positionsberechnung."

    risk_amount = capital * risk_percent / 100
    quantity_by_risk = risk_amount / stop_risk_eur
    quantity_by_value = (capital * 0.25) / price_eur

    quantity = min(quantity_by_risk, quantity_by_value)

    if quantity <= 0:
        return False, "Positionsgröße ungültig."

    with connect() as con:
        con.execute("""
            INSERT INTO position
            (id,symbol,name,currency,quantity,entry,entry_fx,
             stop,target,opened)
            VALUES(1,?,?,?,?,?,?,?,?,?)
        """, (
            symbol, name, currency, quantity, price, fx,
            price * (1 - stop_percent / 100),
            price * (1 + target_percent / 100),
            datetime.now().isoformat()
        ))

    save_bot_state(entries=daily_entries + 1)
    return True, f"Virtueller Kauf: {name}"

def close_position(price, exit_fx, reason):
    pos = get_position()

    if pos is None:
        return

    entry_eur = (
        pos["entry"] if pos["currency"] == "EUR"
        else pos["entry"] / pos["entry_fx"]
    )

    exit_eur = (
        price if pos["currency"] == "EUR"
        else price / exit_fx
    )

    pnl_eur = (
        exit_eur - entry_eur
    ) * pos["quantity"]

    with connect() as con:
        con.execute("""
            INSERT INTO trades
            (symbol,name,entry,exit,quantity,pnl_eur,
             reason,opened,closed)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (
            pos["symbol"], pos["name"], pos["entry"],
            price, pos["quantity"], pnl_eur, reason,
            pos["opened"], datetime.now().isoformat()
        ))

        con.execute("DELETE FROM position WHERE id=1")

    save_balance(get_balance() + pnl_eur)

# ---------------- SIDEBAR ----------------

st.sidebar.title("⚙️ Einstellungen")

stock_name = st.sidebar.selectbox(
    "Aktie auswählen", list(STOCKS.keys())
)

symbol, currency = STOCKS[stock_name]

interval = st.sidebar.selectbox(
    "Zeitintervall", ["5min", "15min", "30min", "1h"]
)

risk_percent = st.sidebar.slider(
    "Risiko pro Trade (%)", 0.1, 1.0, 0.5, 0.1
)

stop_percent = st.sidebar.slider(
    "Stop-Loss (%)", 0.5, 3.0, 1.0, 0.5
)

target_percent = st.sidebar.slider(
    "Take-Profit (%)", 0.5, 6.0, 2.0, 0.5
)

st.sidebar.divider()
st.sidebar.metric("Startkapital", "10.000,00 €")
st.sidebar.metric("Kontostand", f"{get_balance():,.2f} €")

# ---------------- HEADER ----------------

st.title("🧠 NEUROTRADE AI")
st.caption("Version 6.0 · Automated Paper Trading")

bot_active = st.toggle(
    "Automatischen Paper-Trading-Bot aktivieren",
    value=st.session_state.get("bot_active", False)
)

st.session_state.bot_active = bot_active

st.info(
    "Nur virtuelle Käufe und Verkäufe. "
    "Es werden keine echten Börsenorders gesendet."
)

# ---------------- TRADING DASHBOARD ----------------

@st.fragment(run_every="60s")
def trading_dashboard():

    if not API_KEY:
        st.error("Twelve Data API-Key fehlt in den Secrets.")
        return

    try:
        df = get_market_data(symbol, interval, API_KEY)

        if len(df) < 30:
            st.warning("Noch nicht genügend Kursdaten.")
            return

        df = calculate_indicators(df)

        # Only use completed candles
        candle = df.iloc[-2]
        price = float(candle["close"])
        candle_id = str(candle["datetime"])
        current_signal = get_signal(candle)

        pos = get_position()
        fx = 1.0

        if currency == "USD" or (
            pos is not None and pos["currency"] == "USD"
        ):
            fx = get_eurusd(API_KEY)

        last_candle, _, _ = get_bot_state()

        # Process a completed candle only once
        if candle_id != last_candle:

            pos = get_position()

            # Manage open position
            if pos is not None and pos["symbol"] == symbol:

                reason = None
                exit_price = None

                # Conservative assumption if stop and target
                # are both touched inside the same candle:
                # assume stop-loss is hit first.
                if float(candle["low"]) <= pos["stop"]:
                    reason = "Stop-Loss"
                    exit_price = pos["stop"]

                elif float(candle["high"]) >= pos["target"]:
                    reason = "Take-Profit"
                    exit_price = pos["target"]

                elif current_signal == "SELL":
                    reason = "Verkaufssignal"
                    exit_price = price

                if reason:
                    close_position(exit_price, fx, reason)

            # Automatic virtual entry
            if (
                st.session_state.bot_active
                and current_signal == "BUY"
                and get_position() is None
            ):
                opened, message = open_position(
                    stock_name,
                    symbol,
                    currency,
                    price,
                    fx,
                    risk_percent,
                    stop_percent,
                    target_percent
                )

                st.session_state["last_message"] = message

            save_bot_state(candle=candle_id)

        # Dashboard metrics
        capital = get_balance()
        daily_pnl, completed_today = get_daily_stats()
        _, _, entries_today = get_bot_state()

        m1, m2, m3, m4 = st.columns(4)

        m1.metric("Kontostand", f"{capital:,.2f} €")
        m2.metric("Tagesergebnis", f"{daily_pnl:+.2f} €")
        m3.metric("Neue Trades heute", f"{entries_today}/{MAX_TRADES_PER_DAY}")
        m4.metric("EUR/USD", f"{fx:.4f}")

        st.subheader(f"📊 {stock_name} ({symbol})")

        a, b, c, d = st.columns(4)

        a.metric("Kurs", f"{price:.2f} {currency}")
        b.metric("EMA 9", f"{candle['EMA9']:.2f}")
        c.metric("EMA 21", f"{candle['EMA21']:.2f}")

        if pd.notna(candle["VWAP"]):
            d.metric("VWAP", f"{candle['VWAP']:.2f}")
        else:
            d.metric("VWAP", "Nicht verfügbar")

        if current_signal == "BUY":
            st.success("🟢 KAUFSIGNAL")
        elif current_signal == "SELL":
            st.error("🔴 VERKAUFSSIGNAL")
        else:
            st.warning("🟡 ABWARTEN")

        st.caption("Letzte abgeschlossene Kerze: " + candle_id)

        st.subheader("📈 Kursdiagramm")

        st.line_chart(
            df.set_index("datetime")[
                ["close", "EMA9", "EMA21", "VWAP"]
            ],
            height=380
        )

        st.divider()
        st.subheader("Offene Position")

        pos = get_position()

        if pos is not None:

            if pos["symbol"] == symbol:

                entry_eur = (
                    pos["entry"] if currency == "EUR"
                    else pos["entry"] / pos["entry_fx"]
                )

                current_eur = (
                    price if currency == "EUR"
                    else price / fx
                )

                unrealized = (
                    current_eur - entry_eur
                ) * pos["quantity"]

                p1, p2, p3 = st.columns(3)

                p1.metric("Einstieg", f"{pos['entry']:.2f}")
                p2.metric("Stop-Loss", f"{pos['stop']:.2f}")
                p3.metric("Take-Profit", f"{pos['target']:.2f}")

                st.metric(
                    "Virtueller Gewinn / Verlust",
                    f"{unrealized:+.2f} €"
                )

                if st.button("Position manuell verkaufen"):
                    close_position(price, fx, "Manueller Verkauf")
                    st.rerun()

            else:
                st.info(
                    f"Offene Position: {pos['name']} ({pos['symbol']}). "
                    "Wähle diese Aktie, um sie anzuzeigen."
                )

        else:
            st.info("Keine offene Position.")

        st.divider()
        st.subheader("📚 Trade-Historie")

        trades = get_history()

        if not trades.empty:
            st.dataframe(trades, use_container_width=True)
        else:
            st.info("Noch keine abgeschlossenen Trades.")

        st.caption(
            "Automatische Prüfung alle 60 Sekunden, "
            "solange die App aktiv bleibt."
        )

    except Exception as error:
        st.error(f"Fehler beim Trading-System: {error}")

trading_dashboard()

# ---------------- FOOTER ----------------

st.divider()

st.warning(
    "PAPER TRADING ONLY – keine Echtgeldorders. "
    "Die App kann bei Inaktivität pausieren. "
    "Die Datenbank liegt im App-Dateisystem und ist "
    "in der kostenlosen Cloud nicht dauerhaft garantiert. "
    "Stop-Loss und Take-Profit werden anhand abgeschlossener "
    "Kerzen simuliert, nicht in Echtzeit garantiert."
)
