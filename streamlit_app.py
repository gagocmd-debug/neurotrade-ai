
import os
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, date

# ==========================================
# NEUROTRADE AI 3.0
# Automated Paper Trading
# NO REAL MONEY ORDERS
# ==========================================

st.set_page_config(
    page_title="NEUROTRADE AI",
    page_icon="📈",
    layout="wide"
)

# ---------- WHITE DESIGN ----------
st.markdown("""
<style>
.stApp {
    background: #ffffff;
    color: #172033;
}
[data-testid="stSidebar"] {
    background: #f4f7fb;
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

# ---------- API KEY ----------
try:
    API_KEY = st.secrets["TWELVE_DATA_API_KEY"]
except Exception:
    API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")

# ---------- STOCKS ----------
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

# ---------- SESSION STATE ----------
defaults = {
    "capital": 2000.0,
    "position": None,
    "history": [],
    "bot_active": False,
    "daily_pnl": 0.0,
    "daily_trades": 0,
    "daily_date": str(date.today()),
    "last_processed_candle": None,
    "message": "System bereit."
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

if st.session_state.daily_date != str(date.today()):
    st.session_state.daily_date = str(date.today())
    st.session_state.daily_pnl = 0.0
    st.session_state.daily_trades = 0

# ---------- SIDEBAR ----------
st.sidebar.title("⚙️ Bot-Einstellungen")

stock_name = st.sidebar.selectbox(
    "Aktie",
    list(STOCKS.keys())
)

symbol, currency = STOCKS[stock_name]

interval = st.sidebar.selectbox(
    "Zeitrahmen",
    ["5min", "15min", "30min", "1h"]
)

st.sidebar.divider()
st.sidebar.subheader("Risikomanagement")

risk_percent = st.sidebar.slider(
    "Risiko pro Trade (%)",
    0.1, 1.0, 0.5, 0.1
)

stop_percent = st.sidebar.slider(
    "Stop-Loss (%)",
    0.5, 3.0, 1.0, 0.5
)

target_percent = st.sidebar.slider(
    "Take-Profit (%)",
    0.5, 6.0, 2.0, 0.5
)

max_daily_loss = st.sidebar.number_input(
    "Maximaler Tagesverlust (Kontoeinheiten)",
    min_value=5.0,
    max_value=200.0,
    value=15.0,
    step=5.0
)

max_daily_trades = st.sidebar.number_input(
    "Maximale Trades pro Tag",
    min_value=1,
    max_value=20,
    value=3
)

st.sidebar.divider()
st.sidebar.metric(
    "Virtuelles Startkapital",
    f"{st.session_state.capital:.2f}"
)

# ---------- MARKET DATA ----------
@st.cache_data(ttl=60)
def get_data(symbol, interval, api_key):
    if not api_key:
        raise ValueError("API-Key fehlt in Streamlit Secrets.")

    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": 200,
            "apikey": api_key
        },
        timeout=25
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

# ---------- INDICATORS ----------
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

    volume = df["volume"]
    cumulative_volume = volume.cumsum()

    df["VWAP"] = (
        (typical * volume).cumsum()
        / cumulative_volume.replace(0, float("nan"))
    )

    df["Momentum"] = df["close"].pct_change(5) * 100

    return df

def get_signal(row):
    if pd.isna(row["VWAP"]) or pd.isna(row["Momentum"]):
        return "DATEN FEHLEN"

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

# ---------- POSITION MANAGEMENT ----------
def close_position(price, reason):
    pos = st.session_state.position

    if pos is None:
        return

    result = (price - pos["entry"]) * pos["quantity"]

    st.session_state.history.append({
        "Zeit": str(datetime.now()),
        "Aktie": pos["symbol"],
        "Einstieg": round(pos["entry"], 4),
        "Ausstieg": round(price, 4),
        "Stück": round(pos["quantity"], 6),
        "Ergebnis": round(result, 2),
        "Grund": reason
    })

    st.session_state.capital += result
    st.session_state.daily_pnl += result
    st.session_state.position = None
    st.session_state.message = (
        f"Position geschlossen: {reason}. "
        f"Ergebnis: {result:+.2f}"
    )

def open_position(price, current_symbol):
    if st.session_state.position is not None:
        return False

    if st.session_state.daily_pnl <= -max_daily_loss:
        st.session_state.message = "Tagesverlustlimit erreicht."
        return False

    if st.session_state.daily_trades >= max_daily_trades:
        st.session_state.message = "Tageslimit für Trades erreicht."
        return False

    risk_amount = st.session_state.capital * risk_percent / 100

    stop_distance = price * stop_percent / 100

    if stop_distance <= 0:
        return False

    quantity = risk_amount / stop_distance

    # Positionsgröße auf 25 % des virtuellen Kontos begrenzen
    max_quantity = (
        st.session_state.capital * 0.25 / price
    )

    quantity = min(quantity, max_quantity)

    if quantity <= 0:
        return False

    st.session_state.position = {
        "symbol": current_symbol,
        "entry": price,
        "quantity": quantity,
        "stop": price * (1 - stop_percent / 100),
        "target": price * (1 + target_percent / 100)
    }

    st.session_state.daily_trades += 1
    st.session_state.message = (
        f"Virtuelle Position eröffnet: {current_symbol}"
    )

    return True

# ---------- HEADER ----------
st.title("🧠 NEUROTRADE AI")
st.caption("Version 3.0 · Automated Paper Trading")
st.divider()

# ---------- BOT CONTROLS ----------
c1, c2, c3 = st.columns(3)

c1.metric(
    "Kontostand",
    f"{st.session_state.capital:.2f}"
)

c2.metric(
    "Tagesergebnis",
    f"{st.session_state.daily_pnl:+.2f}"
)

c3.metric(
    "Trades heute",
    f"{st.session_state.daily_trades}/{max_daily_trades}"
)

st.subheader("🤖 Trading Bot")

st.warning(
    "Ausschließlich virtuelle Trades. "
    "Kein Broker und keine Echtgeldorders."
)

st.session_state.bot_active = st.toggle(
    "Automatische Paper-Trading-Signale aktivieren",
    value=st.session_state.bot_active
)

st.caption(
    "Bei aktivem Bot wird bei einem neuen Datenstand "
    "ein BUY-Signal automatisch virtuell ausgeführt. "
    "Die App läuft nicht dauerhaft im Hintergrund."
)

# ---------- LOAD DATA ----------
if st.button("🔄 Marktdaten laden / aktualisieren"):
    st.cache_data.clear()

try:
    df = get_data(symbol, interval, API_KEY)

    if len(df) < 30:
        st.warning("Noch nicht genügend Kursdaten.")
    else:
        df = analyze(df)
        latest = df.iloc[-1]

        price = float(latest["close"])
        signal = get_signal(latest)
        candle_id = str(latest["datetime"])

        # AUTOMATIC STOP / TARGET CHECK
        pos = st.session_state.position

        if pos and pos["symbol"] == symbol:
            if price <= pos["stop"]:
                close_position(pos["stop"], "Stop-Loss")

            elif price >= pos["target"]:
                close_position(pos["target"], "Take-Profit")

            elif signal == "SELL":
                close_position(price, "Verkaufssignal")

        # AUTOMATIC PAPER ENTRY
        if (
            st.session_state.bot_active
            and signal == "BUY"
            and st.session_state.position is None
            and st.session_state.last_processed_candle != candle_id
        ):
            opened = open_position(price, symbol)

            if opened:
                st.session_state.message = (
                    "Automatischer virtueller Einstieg ausgelöst."
                )

        st.session_state.last_processed_candle = candle_id

        # ---------- MARKET DASHBOARD ----------
        st.subheader(f"📊 {stock_name} · {symbol}")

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

        # ---------- CHART ----------
        st.subheader("📈 Kursanalyse")

        chart = df.set_index("datetime")[
            ["close", "EMA9", "EMA21", "VWAP"]
        ]

        st.line_chart(chart, height=400)

        # ---------- OPEN POSITION ----------
        st.divider()
        st.subheader("Offene Position")

        pos = st.session_state.position

        if pos:
            if pos["symbol"] == symbol:
                unrealized = (
                    price - pos["entry"]
                ) * pos["quantity"]

                p1, p2, p3 = st.columns(3)

                p1.metric("Einstieg", f"{pos['entry']:.2f}")
                p2.metric("Stop-Loss", f"{pos['stop']:.2f}")
                p3.metric("Take-Profit", f"{pos['target']:.2f}")

                st.metric(
                    "Unrealisierter Gewinn / Verlust",
                    f"{unrealized:+.2f} {currency}"
                )

                if st.button("Position manuell schließen"):
                    close_position(price, "Manuell")
                    st.rerun()

            else:
                st.info(
                    f"Offene Position in {pos['symbol']}. "
                    "Wähle diese Aktie aus, um sie zu verwalten."
                )
        else:
            st.info("Keine offene virtuelle Position.")

        # ---------- HISTORY ----------
        st.divider()
        st.subheader("📚 Trade-Historie")

        if st.session_state.history:
            history_df = pd.DataFrame(
                st.session_state.history
            )

            st.dataframe(
                history_df,
                use_container_width=True
            )
        else:
            st.info("Noch keine abgeschlossenen Trades.")

        st.caption(
            f"Letzter Kurszeitpunkt: {latest['datetime']}"
        )

except Exception as error:
    st.error(f"Fehler beim Datenabruf: {error}")

# ---------- STATUS ----------
st.divider()

st.subheader("Systemstatus")

st.write(
    "Bot: " +
    ("Aktiviert" if st.session_state.bot_active else "Pausiert")
)

st.write(st.session_state.message)

st.caption(
    "Hinweis: Stop-Loss und Take-Profit werden nur geprüft, "
    "wenn neue Daten geladen werden. Kurslücken und Slippage "
    "sind nicht simuliert. Kontostand und Historie werden "
    "derzeit nur in der App-Sitzung gehalten."
)
