
# Calculadora de Costos de Producción Agrícola — v6
# Novedades sobre v5:
# - Dos vistas: Temporada completa | Registro semanal (semanas 1–52)
# - Vista semanal: ingreso por semana, acumulado, tabla resumen y gráfica de progresión
# - Escenarios compatibles con ambas vistas

import json
import io
import datetime as dt
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader

st.set_page_config(page_title="Calculadora de Costos Agrícolas v6", layout="wide")

# ─────────────────────────────────────────────
# Helpers compartidos
# ─────────────────────────────────────────────
COST_COL = {
    "Por hectárea":         "Costo por ha",
    "Totales de temporada": "Costo total (temporada)",
}
WEEK_COL = "Costo semanal"

def money(x, cur):
    try:
        return f"{cur} {x:,.2f}"
    except Exception:
        return f"{cur} {x}"

# — Tablas para vista Temporada completa —
def empty_table(modo):
    col = COST_COL[modo]
    return pd.DataFrame({"Concepto": [""]*3, col: [0.0]*3, "Notas": [""]*3})

def sanitize(df, modo):
    col = COST_COL[modo]
    for c in ["Concepto", col, "Notas"]:
        if c not in df.columns:
            df[c] = 0.0 if c == col else ""
    df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    df["Concepto"] = df["Concepto"].astype(str)
    df["Notas"]    = df["Notas"].astype(str)
    return df[["Concepto", col, "Notas"]]

def records_to_df(records, modo):
    return sanitize(pd.DataFrame(records) if records else empty_table(modo), modo)

def category_totals(cat, modo, hectareas):
    col = COST_COL[modo]
    df  = st.session_state[cat]
    val = df[col].sum() if col in df.columns else 0.0
    if modo == "Por hectárea":
        return val, val * hectareas
    else:
        return (val / hectareas if hectareas else 0.0), val

# — Tablas para vista Semanal —
def empty_week_table():
    return pd.DataFrame({"Concepto": [""]*3, WEEK_COL: [0.0]*3, "Notas": [""]*3})

def sanitize_week(df):
    for c in ["Concepto", WEEK_COL, "Notas"]:
        if c not in df.columns:
            df[c] = 0.0 if c == WEEK_COL else ""
    df[WEEK_COL] = pd.to_numeric(df[WEEK_COL], errors="coerce").fillna(0.0)
    df["Concepto"] = df["Concepto"].astype(str)
    df["Notas"]    = df["Notas"].astype(str)
    return df[["Concepto", WEEK_COL, "Notas"]]

def week_records_to_df(records):
    return sanitize_week(pd.DataFrame(records) if records else empty_week_table())

def week_category_sum(week_data, cat):
    records = week_data.get(cat, [])
    if not records:
        return 0.0
    return sum(float(r.get(WEEK_COL, 0)) for r in records)

def all_weeks_totals():
    """Retorna (ins, mano, otros, total) acumulado de todas las semanas."""
    ins = mano = otros = 0.0
    for wd in st.session_state.semanas.values():
        ins   += week_category_sum(wd, "insumos")
        mano  += week_category_sum(wd, "mano_obra")
        otros += week_category_sum(wd, "otros")
    return ins, mano, otros, ins + mano + otros

# ─────────────────────────────────────────────
# Estado inicial
# ─────────────────────────────────────────────
MODO_DEFAULT = "Por hectárea"
for key, default in [
    ("vista",               "Temporada completa"),
    ("modo",                MODO_DEFAULT),
    ("insumos",             empty_table(MODO_DEFAULT)),
    ("mano_obra",           empty_table(MODO_DEFAULT)),
    ("otros",               empty_table(MODO_DEFAULT)),
    ("semanas",             {}),
    ("semana_activa",       1),
    ("escenarios",          {}),
    ("produccion_total_kg", 0.0),
    ("precio_venta_kg",     0.0),
]:
    if key not in st.session_state:
        st.session_state[key] = default

# ─────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────
with st.sidebar:
    st.header("Configuración")

    nueva_vista = st.radio("Vista", ["Temporada completa", "Registro semanal"],
                           index=["Temporada completa", "Registro semanal"]
                           .index(st.session_state.vista))
    if nueva_vista != st.session_state.vista:
        st.session_state.vista = nueva_vista
        st.rerun()

    st.markdown("---")
    nombre_escenario = st.text_input("Nombre del escenario",
                                     value="Temporada_" + dt.date.today().isoformat())
    moneda    = st.selectbox("Moneda", ["MXN", "USD", "EUR"])
    hectareas = st.number_input("Hectáreas", min_value=0.1, value=10.0, step=1.0)
    cultivo   = st.text_input("Cultivo", value="")

    st.markdown("---")
    st.subheader("Producción e ingresos")
    st.session_state.produccion_total_kg = st.number_input(
        "Producción total (kg)", min_value=0.0,
        value=float(st.session_state.produccion_total_kg), step=1000.0)
    st.session_state.precio_venta_kg = st.number_input(
        f"Precio de venta/kg ({moneda})", min_value=0.0,
        value=float(st.session_state.precio_venta_kg), step=1.0)

    if st.session_state.vista == "Registro semanal":
        st.markdown("---")
        st.subheader("Semana activa")
        st.session_state.semana_activa = st.slider(
            "Selecciona la semana", 1, 52,
            value=st.session_state.semana_activa)
        semanas_con_datos = sorted(st.session_state.semanas.keys())
        if semanas_con_datos:
            st.caption(f"Semanas registradas: {len(semanas_con_datos)} / 52")
            st.caption(", ".join(f"S{s}" for s in semanas_con_datos))
    else:
        st.markdown("---")
        nuevo_modo = st.radio("Modo de captura",
                              ["Por hectárea", "Totales de temporada"],
                              index=["Por hectárea", "Totales de temporada"]
                              .index(st.session_state.modo))
        if nuevo_modo != st.session_state.modo:
            st.session_state.modo      = nuevo_modo
            st.session_state.insumos   = empty_table(nuevo_modo)
            st.session_state.mano_obra = empty_table(nuevo_modo)
            st.session_state.otros     = empty_table(nuevo_modo)
            st.rerun()

produccion_total_kg = st.session_state.produccion_total_kg
precio_venta_kg     = st.session_state.precio_venta_kg

# ─────────────────────────────────────────────
# Título
# ─────────────────────────────────────────────
st.title("Calculadora de Costos Agrícolas v6")
st.caption(f"Vista: **{st.session_state.vista}**  ·  {cultivo or '—'}  ·  {hectareas:.1f} ha  ·  {moneda}")
st.markdown("---")


# ══════════════════════════════════════════════
# VISTA A: TEMPORADA COMPLETA
# ══════════════════════════════════════════════
if st.session_state.vista == "Temporada completa":

    modo = st.session_state.modo
    col  = COST_COL[modo]

    ins_ha,   ins_temp   = category_totals("insumos",   modo, hectareas)
    mano_ha,  mano_temp  = category_totals("mano_obra", modo, hectareas)
    otros_ha, otros_temp = category_totals("otros",     modo, hectareas)
    total_ha             = ins_ha + mano_ha + otros_ha
    total_temporada      = ins_temp + mano_temp + otros_temp
    costo_por_kg         = total_temporada / produccion_total_kg if produccion_total_kg > 0 else 0.0
    ingreso_total        = produccion_total_kg * precio_venta_kg
    margen_total         = ingreso_total - total_temporada
    margen_por_kg        = margen_total / produccion_total_kg if produccion_total_kg > 0 else 0.0
    rendimiento_ha       = produccion_total_kg / hectareas if hectareas > 0 else 0.0
    margen_pct           = margen_total / ingreso_total * 100 if ingreso_total > 0 else 0.0

    # ── Resumen ejecutivo ──
    st.header("Resumen ejecutivo")
    if total_temporada == 0:
        st.info("Ingresa costos para ver el resumen.")
    else:
        r1, r2, r3, r4, r5, r6 = st.columns(6)
        r1.metric("Total por ha",        money(total_ha, moneda))
        r2.metric("Total temporada",     money(total_temporada, moneda))
        r3.metric("Costo por kg",        money(costo_por_kg, moneda) if produccion_total_kg > 0 else "—")
        r4.metric("Ingreso total",       money(ingreso_total, moneda) if precio_venta_kg > 0 else "—")
        r5.metric("Margen total",
                  money(margen_total, moneda) if precio_venta_kg > 0 else "—",
                  delta=f"{margen_pct:.1f}%" if precio_venta_kg > 0 else None,
                  delta_color="normal" if margen_total >= 0 else "inverse")
        r6.metric("Rendimiento (kg/ha)", f"{rendimiento_ha:,.0f}" if produccion_total_kg > 0 else "—")
        if precio_venta_kg > 0:
            (st.success if margen_total >= 0 else st.error)(
                f"Operación **{'rentable' if margen_total >= 0 else 'en pérdida'}** — margen {margen_pct:.1f}%")
    st.markdown("---")

    # ── Ingresar costos ──
    st.header("Ingresar costos")
    tab1, tab2, tab3 = st.tabs(["Insumos", "Mano de obra", "Otros gastos"])

    def render_tab(cat, caption, key):
        df = st.session_state[cat]
        if col not in df.columns:
            df = empty_table(modo)
        st.caption(caption)
        edited = st.data_editor(df, num_rows="dynamic", use_container_width=True, key=key)
        st.session_state[cat] = sanitize(edited, modo)

    with tab1: render_tab("insumos",   "Fertilizantes, pesticidas, semillas…", "tbl_ins")
    with tab2: render_tab("mano_obra", "Cuadrillas, maquinaria, supervisión…", "tbl_mo")
    with tab3: render_tab("otros",     "Energía, agua, arrendamiento, seguros…","tbl_ot")

    # Recomputar tras edición
    ins_ha,   ins_temp   = category_totals("insumos",   modo, hectareas)
    mano_ha,  mano_temp  = category_totals("mano_obra", modo, hectareas)
    otros_ha, otros_temp = category_totals("otros",     modo, hectareas)
    total_ha             = ins_ha + mano_ha + otros_ha
    total_temporada      = ins_temp + mano_temp + otros_temp
    costo_por_kg         = total_temporada / produccion_total_kg if produccion_total_kg > 0 else 0.0
    ingreso_total        = produccion_total_kg * precio_venta_kg
    margen_total         = ingreso_total - total_temporada
    margen_por_kg        = margen_total / produccion_total_kg if produccion_total_kg > 0 else 0.0
    margen_pct           = margen_total / ingreso_total * 100 if ingreso_total > 0 else 0.0
    st.markdown("---")

    # ── Resultados ──
    st.header("Resultados")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Insumos (por ha)",      money(ins_ha,   moneda))
    k2.metric("Mano de obra (por ha)", money(mano_ha,  moneda))
    k3.metric("Otros (por ha)",        money(otros_ha, moneda))
    k4.metric("Total (por ha)",        money(total_ha, moneda))
    if precio_venta_kg > 0:
        msg = (f"**Total temporada:** {money(total_temporada, moneda)}   |   "
               f"**Margen total:** {money(margen_total, moneda)} ({margen_pct:.1f}%)")
        (st.success if margen_total >= 0 else st.error)(msg)
    else:
        st.info(f"**Total temporada:** {money(total_temporada, moneda)}")
    st.markdown("---")

    # ── Punto de equilibrio ──
    st.header("Punto de equilibrio")
    fig_pe = None
    if precio_venta_kg > 0 and total_temporada > 0:
        pe_kg    = total_temporada / precio_venta_kg
        pe_kg_ha = pe_kg / hectareas if hectareas > 0 else 0.0
        p1, p2, p3 = st.columns(3)
        p1.metric("Producción mínima",     f"{pe_kg:,.0f} kg")
        p2.metric("Rendimiento mínimo/ha", f"{pe_kg_ha:,.0f} kg/ha")
        if produccion_total_kg > 0:
            exceso = produccion_total_kg - pe_kg
            p3.metric("Margen sobre PE", f"{exceso:,.0f} kg",
                      delta=f"{exceso/pe_kg*100:.1f}%",
                      delta_color="normal" if exceso >= 0 else "inverse")
        max_kg   = max(pe_kg * 2, produccion_total_kg * 1.2 if produccion_total_kg > 0 else pe_kg * 2)
        kg_range = [i * max_kg / 100 for i in range(101)]
        fig_pe   = go.Figure()
        fig_pe.add_trace(go.Scatter(x=kg_range, y=[total_temporada]*101,
                                    mode="lines", name="Costo total",
                                    line=dict(color="#E53935", width=2, dash="dash")))
        fig_pe.add_trace(go.Scatter(x=kg_range, y=[k * precio_venta_kg for k in kg_range],
                                    mode="lines", name="Ingreso",
                                    line=dict(color="#43A047", width=2)))
        fig_pe.add_vline(x=pe_kg, line_dash="dot", line_color="#FB8C00",
                         annotation_text=f"PE: {pe_kg:,.0f} kg", annotation_position="top right")
        if produccion_total_kg > 0:
            fig_pe.add_vline(x=produccion_total_kg, line_dash="dot", line_color="#1E88E5",
                             annotation_text=f"Actual: {produccion_total_kg:,.0f} kg",
                             annotation_position="top left")
        fig_pe.update_layout(title=f"Punto de equilibrio ({moneda})",
                             xaxis_title="Producción (kg)", yaxis_title=f"Valor ({moneda})",
                             legend=dict(orientation="h"), hovermode="x unified")
        st.plotly_chart(fig_pe, use_container_width=True)
    else:
        st.info("Ingresa precio de venta y costos para calcular el punto de equilibrio.")
    st.markdown("---")

    # ── Gráficas ──
    st.header("Gráficas")
    fig_pie = fig_bar = None
    if total_temporada > 0:
        cats = ["Insumos", "Mano de obra", "Otros"]
        vals = [ins_temp, mano_temp, otros_temp]
        g1, g2 = st.columns(2)
        with g1:
            fig_pie = px.pie(names=cats, values=vals,
                             title=f"Distribución de costos ({moneda})",
                             color_discrete_sequence=px.colors.qualitative.Set2)
            fig_pie.update_traces(textinfo="percent+label")
            st.plotly_chart(fig_pie, use_container_width=True)
        with g2:
            fig_bar = px.bar(x=cats, y=vals,
                             labels={"x": "Categoría", "y": f"Costo ({moneda})"},
                             title=f"Costos por categoría ({moneda})",
                             color=cats,
                             color_discrete_sequence=px.colors.qualitative.Set2)
            fig_bar.update_layout(showlegend=False)
            st.plotly_chart(fig_bar, use_container_width=True)
    else:
        st.info("Ingresa costos para ver las gráficas.")
    st.markdown("---")

    # ── Escenarios ──
    st.header("Escenarios")

    def escenario_actual_tc():
        return {
            "tipo": "temporada_completa",
            "nombre": nombre_escenario, "cultivo": cultivo,
            "moneda": moneda, "hectareas": hectareas, "modo": modo,
            "produccion_total_kg": produccion_total_kg,
            "precio_venta_kg":     precio_venta_kg,
            "insumos":   st.session_state.insumos.to_dict(orient="records"),
            "mano_obra": st.session_state.mano_obra.to_dict(orient="records"),
            "otros":     st.session_state.otros.to_dict(orient="records"),
            "total_ha": total_ha, "total_temporada": total_temporada,
            "costo_por_kg": costo_por_kg, "margen_total": margen_total,
        }

    sg1, sg2 = st.columns(2)
    with sg1:
        st.subheader("Guardar")
        if st.button("Guardar en sesión"):
            st.session_state.escenarios[nombre_escenario] = escenario_actual_tc()
            st.success(f"Guardado '{nombre_escenario}'.")
        if st.session_state.escenarios:
            st.download_button("Descargar todos (JSON)",
                               data=json.dumps(st.session_state.escenarios,
                                               ensure_ascii=False, indent=2).encode(),
                               file_name="escenarios_costos.json", mime="application/json")
    with sg2:
        st.subheader("Cargar")
        uploaded = st.file_uploader("Sube escenarios (.json)", type="json", key="up_tc")
        if uploaded:
            try:
                cargados = json.loads(uploaded.read().decode("utf-8"))
                st.session_state.escenarios.update(cargados)
                st.success(f"Cargados {len(cargados)} escenario(s).")
            except Exception as e:
                st.error(f"Error: {e}")
        if st.session_state.escenarios:
            sel = st.selectbox("Escenario a cargar",
                               ["— selecciona —"] + list(st.session_state.escenarios.keys()))
            if sel != "— selecciona —" and st.button("Cargar escenario"):
                esc = st.session_state.escenarios[sel]
                if esc.get("tipo") == "temporada_completa":
                    st.session_state.modo      = esc["modo"]
                    st.session_state.insumos   = records_to_df(esc["insumos"],   esc["modo"])
                    st.session_state.mano_obra = records_to_df(esc["mano_obra"], esc["modo"])
                    st.session_state.otros     = records_to_df(esc["otros"],     esc["modo"])
                    st.session_state.produccion_total_kg = esc.get("produccion_total_kg", 0.0)
                    st.session_state.precio_venta_kg     = esc.get("precio_venta_kg", 0.0)
                    st.rerun()
                else:
                    st.warning("Ese escenario es de registro semanal.")

    if len(st.session_state.escenarios) >= 2:
        st.subheader("Comparar escenarios")
        nombres = list(st.session_state.escenarios.keys())
        ca, cb  = st.columns(2)
        with ca: esc_a = st.selectbox("Escenario A", nombres, key="cmp_a")
        with cb: esc_b = st.selectbox("Escenario B", nombres,
                                       index=min(1, len(nombres)-1), key="cmp_b")
        if esc_a != esc_b:
            a, b = st.session_state.escenarios[esc_a], st.session_state.escenarios[esc_b]
            filas = [
                ("Cultivo",         a.get("cultivo","—"),
                                    b.get("cultivo","—")),
                ("Hectáreas",       str(a.get("hectareas","—")),
                                    str(b.get("hectareas","—"))),
                ("Total temporada", money(a.get("total_temporada",0), a.get("moneda","MXN")),
                                    money(b.get("total_temporada",0), b.get("moneda","MXN"))),
                ("Costo por kg",    money(a.get("costo_por_kg",0),    a.get("moneda","MXN")),
                                    money(b.get("costo_por_kg",0),    b.get("moneda","MXN"))),
                ("Margen total",    money(a.get("margen_total",0),    a.get("moneda","MXN")),
                                    money(b.get("margen_total",0),    b.get("moneda","MXN"))),
            ]
            st.dataframe(pd.DataFrame(filas, columns=["Indicador", esc_a, esc_b]),
                         use_container_width=True, hide_index=True)
        else:
            st.info("Selecciona dos escenarios diferentes.")
    st.markdown("---")

    # ── Exportar PDF ──
    st.header("Exportar PDF")

    def fig_to_img(fig):
        try:
            return ImageReader(io.BytesIO(
                pio.to_image(fig, format="png", width=700, height=350, scale=2)))
        except Exception:
            return None

    def draw_pdf_tc(buffer):
        c = rl_canvas.Canvas(buffer, pagesize=A4)
        W, H = A4
        x0, y0 = 2*cm, 2*cm
        y = H - y0

        def nl(txt="", dy=14, size=11, bold=False, color=colors.black):
            nonlocal y
            if y < y0 + 2*cm:
                c.showPage(); y = H - y0
            c.setFillColor(color)
            c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            c.drawString(x0, y, str(txt)); y -= dy

        def embed(fig, h=8*cm):
            nonlocal y
            if not fig: return
            img = fig_to_img(fig)
            if not img:
                nl("  [Gráfica omitida — pip install kaleido]", size=9, color=colors.gray)
                return
            if y - h < y0 + 1*cm:
                c.showPage(); y = H - y0
            c.drawImage(img, x0, y - h, width=W-2*x0, height=h, preserveAspectRatio=True)
            y -= h + 0.4*cm

        nl("Calculadora de Costos Agrícolas — Reporte Temporada", size=15, bold=True, dy=20)
        nl(f"Escenario: {nombre_escenario}", bold=True)
        nl(f"Fecha: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}")
        nl(f"Cultivo: {cultivo or '—'} | Moneda: {moneda} | Hectáreas: {hectareas} | Modo: {modo}")
        nl(dy=8)
        nl("Resumen ejecutivo", bold=True, size=13, dy=16)
        nl(f"  Total por ha:    {money(total_ha, moneda)}")
        nl(f"  Total temporada: {money(total_temporada, moneda)}", bold=True)
        if produccion_total_kg > 0:
            nl(f"  Costo por kg:    {money(costo_por_kg, moneda)}")
        if precio_venta_kg > 0:
            nl(f"  Ingreso total:   {money(ingreso_total, moneda)}")
            nl(f"  Margen total:    {money(margen_total, moneda)} ({margen_pct:.1f}%)",
               bold=True, color=colors.green if margen_total >= 0 else colors.red)
        nl(dy=8)
        col_val = COST_COL[modo]
        def dump(title, df):
            nl(title, bold=True, dy=15)
            for _, row in df.iterrows():
                c_ = str(row.get("Concepto","")).strip()
                if not c_: continue
                v = float(row.get(col_val, 0))
                n = str(row.get("Notas","")).strip()
                nl(f"  • {c_}: {money(v, moneda)}" + (f"  [{n}]" if n else ""))
            nl(dy=4)
        dump("Insumos", st.session_state.insumos)
        dump("Mano de obra", st.session_state.mano_obra)
        dump("Otros gastos", st.session_state.otros)
        if precio_venta_kg > 0 and total_temporada > 0:
            pe = total_temporada / precio_venta_kg
            nl("Punto de equilibrio", bold=True, size=13, dy=16)
            nl(f"  Producción mínima:  {pe:,.0f} kg")
            nl(f"  Rendimiento mínimo: {pe/hectareas:,.0f} kg/ha")
            nl(dy=8)
        if total_temporada > 0 and any(f is not None for f in [fig_pie, fig_bar, fig_pe]):
            c.showPage(); y = H - y0
            nl("Gráficas", bold=True, size=13, dy=18)
            embed(fig_pie); embed(fig_bar); embed(fig_pe)
        c.showPage(); c.save()

    nombre_pdf = st.text_input("Nombre del archivo PDF",
                                value=f"{nombre_escenario}_costos.pdf")
    if st.button("Generar PDF"):
        buf = io.BytesIO()
        draw_pdf_tc(buf)
        st.download_button("Descargar PDF", data=buf.getvalue(),
                           file_name=nombre_pdf, mime="application/pdf")
    st.caption("Para gráficas en PDF: `pip install kaleido`")


# ══════════════════════════════════════════════
# VISTA B: REGISTRO SEMANAL
# ══════════════════════════════════════════════
else:
    semana      = st.session_state.semana_activa
    semana_data = st.session_state.semanas.get(semana, {})
    ins_df      = week_records_to_df(semana_data.get("insumos",   []))
    mano_df     = week_records_to_df(semana_data.get("mano_obra", []))
    otros_df    = week_records_to_df(semana_data.get("otros",     []))

    acc_ins, acc_mano, acc_otros, acc_total = all_weeks_totals()
    acc_ha          = acc_total / hectareas if hectareas > 0 else 0.0
    costo_por_kg_s  = acc_total / produccion_total_kg if produccion_total_kg > 0 else 0.0
    ingreso_total_s = produccion_total_kg * precio_venta_kg
    margen_total_s  = ingreso_total_s - acc_total
    margen_pct_s    = margen_total_s / ingreso_total_s * 100 if ingreso_total_s > 0 else 0.0
    semanas_reg     = len(st.session_state.semanas)

    # ── Banner resumen acumulado ──
    st.header(f"Registro semanal — Semana {semana} de 52")

    if acc_total > 0:
        b1, b2, b3, b4, b5 = st.columns(5)
        b1.metric("Semanas registradas", f"{semanas_reg} / 52")
        b2.metric("Gasto acumulado",     money(acc_total, moneda))
        b3.metric("Gasto acumulado/ha",  money(acc_ha, moneda))
        b4.metric("Costo/kg acumulado",
                  money(costo_por_kg_s, moneda) if produccion_total_kg > 0 else "—")
        b5.metric("Margen estimado",
                  money(margen_total_s, moneda) if precio_venta_kg > 0 else "—",
                  delta=f"{margen_pct_s:.1f}%" if precio_venta_kg > 0 else None,
                  delta_color="normal" if margen_total_s >= 0 else "inverse")
        if precio_venta_kg > 0:
            (st.success if margen_total_s >= 0 else st.error)(
                f"Margen estimado al día de hoy: **{margen_pct_s:.1f}%**")
    else:
        st.info("Usa el slider del sidebar para seleccionar la semana e ingresa los costos.")

    st.markdown("---")

    # ── Ingreso de costos de la semana ──
    tiene_datos = semana in st.session_state.semanas
    st.subheader(f"Costos — Semana {semana}" + (" ✅" if tiene_datos else ""))
    st.caption("Ingresa todos los gastos que ocurrieron durante esta semana.")

    tab1, tab2, tab3 = st.tabs(["Insumos", "Mano de obra", "Otros gastos"])
    with tab1:
        st.caption("Fertilizantes, pesticidas, semillas aplicados esta semana.")
        ins_df  = sanitize_week(st.data_editor(ins_df,  num_rows="dynamic",
                                               use_container_width=True, key=f"w_ins_{semana}"))
    with tab2:
        st.caption("Jornales, maquinaria, supervisión de esta semana.")
        mano_df = sanitize_week(st.data_editor(mano_df, num_rows="dynamic",
                                               use_container_width=True, key=f"w_mo_{semana}"))
    with tab3:
        st.caption("Energía, agua, fletes, otros gastos de la semana.")
        otros_df= sanitize_week(st.data_editor(otros_df,num_rows="dynamic",
                                               use_container_width=True, key=f"w_ot_{semana}"))

    sem_ins   = ins_df[WEEK_COL].sum()
    sem_mano  = mano_df[WEEK_COL].sum()
    sem_otros = otros_df[WEEK_COL].sum()
    sem_total = sem_ins + sem_mano + sem_otros

    sw1, sw2, sw3, sw4 = st.columns(4)
    sw1.metric("Insumos esta semana", money(sem_ins,   moneda))
    sw2.metric("Mano de obra",        money(sem_mano,  moneda))
    sw3.metric("Otros",               money(sem_otros, moneda))
    sw4.metric("Total semana",        money(sem_total, moneda))

    cg, cb_ = st.columns(2)
    with cg:
        if st.button(f"Guardar semana {semana}", type="primary"):
            st.session_state.semanas[semana] = {
                "insumos":   ins_df.to_dict(orient="records"),
                "mano_obra": mano_df.to_dict(orient="records"),
                "otros":     otros_df.to_dict(orient="records"),
            }
            st.success(f"Semana {semana} guardada.")
            st.rerun()
    with cb_:
        if tiene_datos and st.button(f"Borrar semana {semana}"):
            del st.session_state.semanas[semana]
            st.warning(f"Semana {semana} eliminada.")
            st.rerun()

    st.markdown("---")

    # ── Tabla y gráficas de todas las semanas ──
    if st.session_state.semanas:
        st.subheader("Resumen de todas las semanas")

        filas_sem = []
        acum = 0.0
        for s in range(1, 53):
            if s not in st.session_state.semanas:
                continue
            wd  = st.session_state.semanas[s]
            i   = week_category_sum(wd, "insumos")
            m   = week_category_sum(wd, "mano_obra")
            o   = week_category_sum(wd, "otros")
            tot = i + m + o
            acum += tot
            filas_sem.append({
                "Semana": f"S{s}", "Insumos": round(i, 2),
                "Mano de obra": round(m, 2), "Otros": round(o, 2),
                "Total semana": round(tot, 2), "Acumulado": round(acum, 2),
            })

        df_sem = pd.DataFrame(filas_sem)
        st.dataframe(df_sem, use_container_width=True, hide_index=True)
        st.markdown("---")

        # Gráficas
        st.subheader("Gráficas de progresión")

        fig_stack = go.Figure()
        fig_stack.add_trace(go.Bar(name="Insumos",      x=df_sem["Semana"],
                                   y=df_sem["Insumos"],      marker_color="#66BB6A"))
        fig_stack.add_trace(go.Bar(name="Mano de obra", x=df_sem["Semana"],
                                   y=df_sem["Mano de obra"], marker_color="#42A5F5"))
        fig_stack.add_trace(go.Bar(name="Otros",        x=df_sem["Semana"],
                                   y=df_sem["Otros"],        marker_color="#FFA726"))
        fig_stack.update_layout(barmode="stack",
                                title=f"Gasto por semana ({moneda})",
                                xaxis_title="Semana", yaxis_title=f"Costo ({moneda})",
                                legend=dict(orientation="h"))

        fig_acum = go.Figure()
        fig_acum.add_trace(go.Scatter(x=df_sem["Semana"], y=df_sem["Acumulado"],
                                      mode="lines+markers", name="Gasto acumulado",
                                      line=dict(color="#E53935", width=2),
                                      fill="tozeroy", fillcolor="rgba(229,57,53,0.1)"))
        fig_acum.update_layout(title=f"Gasto acumulado ({moneda})",
                               xaxis_title="Semana", yaxis_title=f"Acumulado ({moneda})")

        g1, g2 = st.columns(2)
        with g1: st.plotly_chart(fig_stack, use_container_width=True)
        with g2: st.plotly_chart(fig_acum,  use_container_width=True)

        fig_pie_s = px.pie(
            names=["Insumos", "Mano de obra", "Otros"],
            values=[acc_ins, acc_mano, acc_otros],
            title=f"Distribución acumulada ({moneda})",
            color_discrete_sequence=["#66BB6A", "#42A5F5", "#FFA726"],
        )
        fig_pie_s.update_traces(textinfo="percent+label")

        st.markdown("---")
        st.subheader("Punto de equilibrio (costos acumulados)")
        fig_pe_s = None
        if precio_venta_kg > 0 and acc_total > 0:
            pe_s    = acc_total / precio_venta_kg
            pe_ha_s = pe_s / hectareas if hectareas > 0 else 0.0
            ps1, ps2, ps3 = st.columns(3)
            ps1.metric("Producción mínima",     f"{pe_s:,.0f} kg")
            ps2.metric("Rendimiento mínimo/ha", f"{pe_ha_s:,.0f} kg/ha")
            if produccion_total_kg > 0:
                exc = produccion_total_kg - pe_s
                ps3.metric("Margen sobre PE", f"{exc:,.0f} kg",
                           delta=f"{exc/pe_s*100:.1f}%",
                           delta_color="normal" if exc >= 0 else "inverse")
            max_k    = max(pe_s * 2, produccion_total_kg * 1.2 if produccion_total_kg > 0 else pe_s * 2)
            kr       = [i * max_k / 100 for i in range(101)]
            fig_pe_s = go.Figure()
            fig_pe_s.add_trace(go.Scatter(x=kr, y=[acc_total]*101, mode="lines",
                                          name="Costo acumulado",
                                          line=dict(color="#E53935", width=2, dash="dash")))
            fig_pe_s.add_trace(go.Scatter(x=kr, y=[k*precio_venta_kg for k in kr],
                                          mode="lines", name="Ingreso",
                                          line=dict(color="#43A047", width=2)))
            fig_pe_s.add_vline(x=pe_s, line_dash="dot", line_color="#FB8C00",
                               annotation_text=f"PE: {pe_s:,.0f} kg")
            if produccion_total_kg > 0:
                fig_pe_s.add_vline(x=produccion_total_kg, line_dash="dot", line_color="#1E88E5",
                                   annotation_text=f"Actual: {produccion_total_kg:,.0f} kg")
            fig_pe_s.update_layout(title=f"Punto de equilibrio acumulado ({moneda})",
                                   xaxis_title="Producción (kg)", yaxis_title=f"Valor ({moneda})",
                                   hovermode="x unified")
            pa, pb = st.columns(2)
            with pa: st.plotly_chart(fig_pie_s, use_container_width=True)
            with pb: st.plotly_chart(fig_pe_s,  use_container_width=True)
        else:
            st.plotly_chart(fig_pie_s, use_container_width=True)
            st.info("Ingresa precio de venta/kg (sidebar) para ver el punto de equilibrio.")

        st.markdown("---")

        # ── Escenarios semanales ──
        st.subheader("Guardar / cargar registro semanal")

        def escenario_semanal():
            return {
                "tipo": "semanal",
                "nombre": nombre_escenario, "cultivo": cultivo,
                "moneda": moneda, "hectareas": hectareas,
                "produccion_total_kg": produccion_total_kg,
                "precio_venta_kg":     precio_venta_kg,
                "semanas":        {str(k): v for k, v in st.session_state.semanas.items()},
                "total_acumulado": acc_total,
                "margen_total":    margen_total_s,
            }

        es1, es2 = st.columns(2)
        with es1:
            if st.button("Guardar registro en sesión"):
                st.session_state.escenarios[nombre_escenario] = escenario_semanal()
                st.success(f"Guardado '{nombre_escenario}'.")
            if st.session_state.escenarios:
                st.download_button("Descargar todos (JSON)",
                                   data=json.dumps(st.session_state.escenarios,
                                                   ensure_ascii=False, indent=2).encode(),
                                   file_name="escenarios_costos.json", mime="application/json")
        with es2:
            uploaded_s = st.file_uploader("Cargar escenarios (.json)", type="json", key="up_s")
            if uploaded_s:
                try:
                    cargados = json.loads(uploaded_s.read().decode("utf-8"))
                    st.session_state.escenarios.update(cargados)
                    st.success(f"Cargados {len(cargados)} escenario(s).")
                except Exception as e:
                    st.error(f"Error: {e}")
            if st.session_state.escenarios:
                sel = st.selectbox("Escenario a cargar",
                                   ["— selecciona —"] + list(st.session_state.escenarios.keys()),
                                   key="sel_s")
                if sel != "— selecciona —" and st.button("Cargar", key="btn_load_s"):
                    esc = st.session_state.escenarios[sel]
                    if esc.get("tipo") == "semanal":
                        st.session_state.semanas = {int(k): v
                                                    for k, v in esc["semanas"].items()}
                        st.session_state.produccion_total_kg = esc.get("produccion_total_kg", 0.0)
                        st.session_state.precio_venta_kg     = esc.get("precio_venta_kg", 0.0)
                        st.rerun()
                    else:
                        st.warning("Ese escenario es de Temporada completa.")

        st.markdown("---")

        # ── Exportar PDF semanal ──
        st.subheader("Exportar PDF del registro semanal")

        def fig_to_img_s(fig):
            try:
                return ImageReader(io.BytesIO(
                    pio.to_image(fig, format="png", width=700, height=350, scale=2)))
            except Exception:
                return None

        def draw_pdf_semanal(buffer):
            c = rl_canvas.Canvas(buffer, pagesize=A4)
            W, H = A4
            x0, y0 = 2*cm, 2*cm
            y = H - y0

            def nl(txt="", dy=14, size=11, bold=False, color=colors.black):
                nonlocal y
                if y < y0 + 2*cm:
                    c.showPage(); y = H - y0
                c.setFillColor(color)
                c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
                c.drawString(x0, y, str(txt)); y -= dy

            def embed(fig, h=7*cm):
                nonlocal y
                if not fig: return
                img = fig_to_img_s(fig)
                if not img:
                    nl("  [Gráfica omitida — pip install kaleido]",
                       size=9, color=colors.gray); return
                if y - h < y0 + 1*cm:
                    c.showPage(); y = H - y0
                c.drawImage(img, x0, y - h, width=W-2*x0, height=h, preserveAspectRatio=True)
                y -= h + 0.4*cm

            nl("Calculadora de Costos Agrícolas — Registro Semanal", size=15, bold=True, dy=20)
            nl(f"Escenario: {nombre_escenario}", bold=True)
            nl(f"Fecha: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}")
            nl(f"Cultivo: {cultivo or '—'} | Moneda: {moneda} | Hectáreas: {hectareas}")
            nl(f"Semanas registradas: {semanas_reg}", dy=20)
            nl("Resumen acumulado", bold=True, size=13, dy=16)
            nl(f"  Insumos:         {money(acc_ins,   moneda)}")
            nl(f"  Mano de obra:    {money(acc_mano,  moneda)}")
            nl(f"  Otros:           {money(acc_otros, moneda)}")
            nl(f"  TOTAL acumulado: {money(acc_total, moneda)}", bold=True)
            nl(f"  Costo por ha:    {money(acc_ha, moneda)}")
            if produccion_total_kg > 0:
                nl(f"  Costo por kg:    {money(costo_por_kg_s, moneda)}")
            if precio_venta_kg > 0:
                nl(f"  Ingreso total:   {money(ingreso_total_s, moneda)}")
                nl(f"  Margen estimado: {money(margen_total_s, moneda)} ({margen_pct_s:.1f}%)",
                   bold=True, color=colors.green if margen_total_s >= 0 else colors.red)
            nl(dy=8)
            nl("Detalle por semana", bold=True, size=13, dy=16)
            for row in filas_sem:
                nl(f"  {row['Semana']}: {money(row['Total semana'], moneda)}"
                   f"  (Ins {money(row['Insumos'], moneda)} | "
                   f"MO {money(row['Mano de obra'], moneda)} | "
                   f"Otros {money(row['Otros'], moneda)})")
            nl(dy=8)
            if precio_venta_kg > 0 and acc_total > 0:
                pe = acc_total / precio_venta_kg
                nl("Punto de equilibrio", bold=True, size=13, dy=16)
                nl(f"  Producción mínima:  {pe:,.0f} kg")
                nl(f"  Rendimiento mínimo: {pe/hectareas:,.0f} kg/ha")
                nl(dy=8)
            c.showPage(); y = H - y0
            nl("Gráficas", bold=True, size=13, dy=18)
            embed(fig_stack); embed(fig_acum); embed(fig_pie_s)
            if fig_pe_s: embed(fig_pe_s)
            c.showPage(); c.save()

        nombre_pdf_s = st.text_input("Nombre del PDF",
                                     value=f"{nombre_escenario}_semanal.pdf")
        if st.button("Generar PDF semanal"):
            buf = io.BytesIO()
            draw_pdf_semanal(buf)
            st.download_button("Descargar PDF", data=buf.getvalue(),
                               file_name=nombre_pdf_s, mime="application/pdf")
        st.caption("Para gráficas en PDF: `pip install kaleido`")

st.markdown("---")
st.caption("© 2025 Hydrobit — Este reporte es informativo y no sustituye un análisis financiero formal.")
