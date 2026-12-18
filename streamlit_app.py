
import os
import sqlite3
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, date

# =====================================================
# NEUROTRADE AI 4.0
# Persistent Paper Trading + EUR/USD + Auto Refresh
# NO REAL MONEY ORDERS
# =====================================================

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

DB_FILE = "neurotrade.db"
INITIAL_CAPITAL = 2000.0

# ---------------- WHITE DESIGN ----------------

st.markdown("""
<style>
.stApp {
    background: #ffffff;
    color: #172033;
}
[data-testid="stSidebar"] {
    background: #f4f7fb;
    border-right: 1px solid #e3eaf2;
}
[data-testid="stMetric"] {
    background: #f4f7fb;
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

# ---------------- STOCKS ----------------

STOCKS = {
    "Apple": ("AAPL", "USD"),
    "NVIDIA": ("NVDA", "USD"),
    "Microsoft": ("MSFT", "USD"),
    "Amazon": ("AMZN", "USD"),
    "Alphabet": ("GOOGL", "USD"),
    "SAP": ("SAP:XETR", "EUR"),
    "Siemens": ("SIE:XETR", "EUR"),
    "Allianz": ("ALV:XETR", "EUR"),
    "Deutsche Telekom": ("DTE:XETR", "EUR"),
    "Mercedes-Benz": ("MBG:XETR", "EUR")
}

# ---------------- DATABASE ----------------

def db():
    return sqlite3.connect(DB_FILE, timeout=20)

def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS account (
                id INTEGER PRIMARY KEY,
                capital REAL NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS position (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                symbol TEXT,
                name TEXT,
                currency TEXT,
                quantity REAL,
                entry REAL,
                entry_fx REAL,
                stop REAL,
                target REAL,
                opened_at TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                entry REAL,
                exit REAL,
                quantity REAL,
                pnl_eur REAL,
                reason TEXT,
                opened_at TEXT,
                closed_at TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS bot_state (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                last_candle TEXT
            )
        """)

        con.execute(
            "INSERT OR IGNORE INTO account(id, capital) VALUES(1, ?)",
            (INITIAL_CAPITAL,)
        )

        con.execute(
            "INSERT OR IGNORE INTO bot_state(id, last_candle) VALUES(1, '')"
        )

init_db()

# ---------------- DATABASE HELPERS ----------------

def get_capital():
    with db() as con:
        row = con.execute(
            "SELECT capital FROM account WHERE id=1"
        ).fetchone()
    return float(row[0])

def save_capital(value):
    with db() as con:
        con.execute(
            "UPDATE account SET capital=? WHERE id=1",
            (float(value),)
        )

def get_position():
    with db() as con:
        row = con.execute(
            "SELECT symbol,name,currency,quantity,entry,"
            "entry_fx,stop,target,opened_at "
            "FROM position WHERE id=1"
        ).fetchone()

    if not row:
        return None

    keys = [
        "symbol", "name", "currency", "quantity",
        "entry", "entry_fx", "stop", "target", "opened_at"
    ]

    return dict(zip(keys, row))

def get_history():
    with db() as con:
        rows = con.execute("""
            SELECT symbol,entry,exit,quantity,pnl_eur,
                   reason,opened_at,closed_at
            FROM trades ORDER BY id DESC
        """).fetchall()

    return pd.DataFrame(rows, columns=[
        "Symbol", "Einstieg", "Ausstieg", "Stück",
        "Ergebnis EUR", "Grund", "Eröffnet", "Geschlossen"
    ])

def get_daily_stats():
    today = date.today().isoformat()

    with db() as con:
        row = con.execute("""
            SELECT COALESCE(SUM(pnl_eur),0), COUNT(*)
            FROM trades
            WHERE substr(closed_at,1,10)=?
        """, (today,)).fetchone()

    return float(row[0]), int(row[1])

def get_last_candle():
    with db() as con:
        row = con.execute(
            "SELECT last_candle FROM bot_state WHERE id=1"
        ).fetchone()
    return row[0] if row else ""

def save_last_candle(value):
    with db() as con:
        con.execute(
            "UPDATE bot_state SET last_candle=? WHERE id=1",
            (value,)
        )

# ---------------- MARKET DATA ----------------

def get_data(symbol, interval):
    if not API_KEY:
        raise ValueError("Twelve Data API-Key fehlt.")

    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": 200,
            "apikey": API_KEY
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

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["volume"] = pd.to_numeric(
        df.get("volume", 0), errors="coerce"
    ).fillna(0)

    df["datetime"] = pd.to_datetime(df["datetime"])

    return (
        df.sort_values("datetime")
        .dropna(subset=["close"])
        .reset_index(drop=True)
    )

# ---------------- CURRENCY CONVERSION ----------------

def get_eurusd():
    """Returns USD per EUR, e.g. 1.08."""
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": "EUR/USD",
            "interval": "1day",
            "outputsize": 2,
            "apikey": API_KEY
        },
        timeout=20
    )

    response.raise_for_status()
    result = response.json()

    if "values" not in result:
        raise ValueError(
            "EUR/USD-Wechselkurs nicht verfügbar: "
            + result.get("message", "Unbekannter Fehler")
        )

    rate = float(result["values"][0]["close"])

    if rate <= 0:
        raise ValueError("Ungültiger EUR/USD-Wechselkurs.")

    return rate

# ---------------- INDICATORS ----------------

def analyze(df):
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

    # VWAP resets at each calendar day
    session = df["datetime"].dt.date

    cumulative_volume = df["volume"].groupby(session).cumsum()

    cumulative_value = (
        typical * df["volume"]
    ).groupby(session).cumsum()

    df["VWAP"] = (
        cumulative_value
        / cumulative_volume.replace(0, float("nan"))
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

# ---------------- RISK MANAGEMENT ----------------

def open_position(name, symbol, currency, price, eurusd,
                  risk_percent, stop_percent, target_percent):

    if get_position() is not None:
        return False, "Es gibt bereits eine offene Position."

    daily_pnl, daily_count = get_daily_stats()

    if daily_pnl <= -15:
        return False, "Tagesverlustlimit erreicht."

    if daily_count >= 3:
        return False, "Maximal 3 abgeschlossene Trades pro Tag."

    capital = get_capital()

    # EUR per one share of stock
    eur_per_share = (
        price if currency == "EUR"
        else price / eurusd
    )

    stop_distance = price * stop_percent / 100

    stop_risk_eur = (
        stop_distance if currency == "EUR"
        else stop_distance / eurusd
    )

    if stop_risk_eur <= 0:
        return False, "Ungültiger Stop-Abstand."

    risk_amount = capital * risk_percent / 100
    quantity_by_risk = risk_amount / stop_risk_eur

    max_position_eur = capital * 0.25
    quantity_by_value = max_position_eur / eur_per_share

    quantity = min(quantity_by_risk, quantity_by_value)

    if quantity <= 0:
        return False, "Positionsgröße ungültig."

    stop = price * (1 - stop_percent / 100)
    target = price * (1 + target_percent / 100)

    with db() as con:
        con.execute("""
            INSERT OR REPLACE INTO position
            (id,symbol,name,currency,quantity,entry,entry_fx,
             stop,target,opened_at)
            VALUES(1,?,?,?,?,?,?,?,?,?)
        """, (
            symbol, name, currency, quantity, price,
            eurusd, stop, target, datetime.now().isoformat()
        ))

    return True, "Virtuelle Position eröffnet."

def close_position(price, eurusd, reason):
    pos = get_position()

    if pos is None:
        return

    pnl_native = (
        price - pos["entry"]
    ) * pos["quantity"]

    pnl_eur = (
        pnl_native if pos["currency"] == "EUR"
        else pnl_native / eurusd
    )

    capital = get_capital()

    with db() as con:
        con.execute("""
            INSERT INTO trades
            (symbol,entry,exit,quantity,pnl_eur,reason,
             opened_at,closed_at)
            VALUES(?,?,?,?,?,?,?,?)
        """, (
            pos["symbol"], pos["entry"], price,
            pos["quantity"], pnl_eur, reason,
            pos["opened_at"], datetime.now().isoformat()
        ))

        con.execute("DELETE FROM position WHERE id=1")

    save_capital(capital + pnl_eur)

# ---------------- SIDEBAR ----------------

st.sidebar.title("⚙️ NEUROTRADE AI")

stock_name = st.sidebar.selectbox(
    "Aktie auswählen", list(STOCKS.keys())
)

symbol, currency = STOCKS[stock_name]

interval = st.sidebar.selectbox(
    "Zeitrahmen", ["5min", "15min", "30min", "1h"]
)

st.sidebar.divider()
st.sidebar.subheader("Risikomanagement")

risk_percent = st.sidebar.slider(
    "Risiko pro Trade (%)", 0.1, 1.0, 0.5, 0.1
)

stop_percent = st.sidebar.slider(
    "Stop-Loss (%)", 0.5, 3.0, 1.0, 0.5
)

target_percent = st.sidebar.slider(
    "Take-Profit (%)", 0.5, 6.0, 2.0, 0.5
)

st.sidebar.caption(
    "Maximaler Tagesverlust: 15 EUR | Maximal 3 Trades/Tag"
)

st.sidebar.metric("Kontostand", f"{get_capital():,.2f} €")

# ---------------- BOT SWITCH ----------------

st.title("🧠 NEUROTRADE AI")
st.caption("Version 4.0 · Persistent Paper Trading")
st.divider()

bot_active = st.toggle(
    "Automatischen Paper-Trading-Bot aktivieren",
    value=st.session_state.get("bot_active", False)
)

st.session_state.bot_active = bot_active

st.info(
    "Der Bot simuliert ausschließlich virtuelle Trades. "
    "Die Datenprüfung läuft etwa einmal pro Minute, "
    "solange die App geöffnet und aktiv ist."
)

# ---------------- MAIN ENGINE ----------------

@st.fragment(run_every="60s")
def trading_dashboard():

    if not API_KEY:
        st.error("API-Key fehlt. Bitte Streamlit Secrets prüfen.")
        return

    try:
        df = get_data(symbol, interval)
        df = analyze(df)

        if len(df) < 30:
            st.warning("Noch nicht genügend Kursdaten.")
            return

        latest = df.iloc[-1]
        price = float(latest["close"])
        candle_id = str(latest["datetime"])
        signal = get_signal(latest)

        eurusd = 1.0

        if currency == "USD" or (
            get_position() and get_position()["currency"] == "USD"
        ):
            eurusd = get_eurusd()

        # Manage an existing position
        pos = get_position()

        if pos and pos["symbol"] == symbol:
            exit_price = None
            reason = None

            if price <= pos["stop"]:
                exit_price = pos["stop"]
                reason = "Stop-Loss"

            elif price >= pos["target"]:
                exit_price = pos["target"]
                reason = "Take-Profit"

            elif signal == "SELL":
                exit_price = price
                reason = "Verkaufssignal"

            if exit_price is not None:
                close_position(exit_price, eurusd, reason)
                st.success(
                    f"Position geschlossen: {reason}"
                )

        # Only act once per new candle
        last_candle = get_last_candle()

        if candle_id != last_candle:
            if (
                st.session_state.bot_active
                and signal == "BUY"
                and get_position() is None
            ):
                opened, message = open_position(
                    stock_name,
                    symbol,
                    currency,
                    price,
                    eurusd,
                    risk_percent,
                    stop_percent,
                    target_percent
                )

                st.session_state.last_message = message

            save_last_candle(candle_id)

        # Metrics
        daily_pnl, daily_count = get_daily_stats()
        capital = get_capital()

        m1, m2, m3, m4 = st.columns(4)

        m1.metric("Kontostand", f"{capital:,.2f} €")
        m2.metric("Tagesergebnis", f"{daily_pnl:+.2f} €")
        m3.metric("Trades heute", f"{daily_count}/3")
        m4.metric("EUR/USD", f"{eurusd:.4f}")

        st.subheader(f"📊 {stock_name} ({symbol})")

        a, b, c, d = st.columns(4)

        a.metric("Kurs", f"{price:.2f} {currency}")
        b.metric("EMA 9", f"{latest['EMA9']:.2f}")
        c.metric("EMA 21", f"{latest['EMA21']:.2f}")

        if pd.notna(latest["VWAP"]):
            d.metric("VWAP", f"{latest['VWAP']:.2f}")
        else:
            d.metric("VWAP", "Nicht verfügbar")

        st.subheader("Handelssignal")

        if signal == "BUY":
            st.success("🟢 KAUFSIGNAL")
        elif signal == "SELL":
            st.error("🔴 VERKAUFSSIGNAL")
        else:
            st.warning("🟡 ABWARTEN")

        st.caption(
            "Letzte Kerze: " + candle_id
        )

        st.subheader("📈 Kursdiagramm")

        st.line_chart(
            df.set_index("datetime")[
                ["close", "EMA9", "EMA21", "VWAP"]
            ],
            height=380
        )

        # Open position
        st.divider()
        st.subheader("Offene Position")

        pos = get_position()

        if pos:
            if pos["symbol"] == symbol:
                pnl_native = (
                    price - pos["entry"]
                ) * pos["quantity"]

                pnl_eur = (
                    pnl_native if currency == "EUR"
                    else pnl_native / eurusd
                )

                p1, p2, p3 = st.columns(3)
                p1.metric("Einstieg", f"{pos['entry']:.2f}")
                p2.metric("Stop-Loss", f"{pos['stop']:.2f}")
                p3.metric("Take-Profit", f"{pos['target']:.2f}")

                st.metric(
                    "Unrealisierter Gewinn / Verlust",
                    f"{pnl_eur:+.2f} €"
                )

                if st.button("Position manuell schließen"):
                    close_position(price, eurusd, "Manuell")
                    st.rerun()
            else:
                st.info(
                    f"Offene Position: {pos['name']} ({pos['symbol']}). "
                    "Wähle diese Aktie, um sie anzuzeigen."
                )
        else:
            st.info("Keine offene Position.")

        # History
        st.divider()
        st.subheader("📚 Trade-Historie")

        history = get_history()

        if not history.empty:
            st.dataframe(
                history,
                use_container_width=True
            )
        else:
            st.info("Noch keine abgeschlossenen Trades.")

        st.caption(
            "Aktualisierung: ungefähr alle 60 Sekunden, "
            "solange die App aktiv bleibt."
        )

    except Exception as error:
        st.error(f"Fehler: {error}")

trading_dashboard()

# ---------------- FOOTER ----------------

st.divider()

st.warning(
    "PAPER TRADING ONLY – keine echten Börsenorders. "
    "Stop-Loss und Take-Profit werden nur bei einer "
    "Datenprüfung erkannt. Kurslücken und Slippage "
    "können zu abweichenden Simulationsergebnissen führen."
)
