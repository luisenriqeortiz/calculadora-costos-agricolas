
# Calculadora de Costos de Producción Agrícola — v5
# Mejoras sobre v4:
# - Sidebar de configuración y navegación
# - Resumen ejecutivo al inicio
# - Punto de equilibrio con gráfica
# - Gráficas incluidas en el PDF (requiere: pip install kaleido)
# - Sin código duplicado por modo de captura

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

st.set_page_config(page_title="Calculadora de Costos Agrícolas v5", layout="wide")

# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
COST_COL = {
    "Por hectárea":         "Costo por ha",
    "Totales de temporada": "Costo total (temporada)",
}

def money(x, cur):
    try:
        return f"{cur} {x:,.2f}"
    except Exception:
        return f"{cur} {x}"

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
    return sanitize(pd.DataFrame(records), modo)

def category_totals(cat, modo, hectareas):
    """Devuelve (costo_por_ha, costo_total_temporada) para una categoría."""
    col = COST_COL[modo]
    df  = st.session_state[cat]
    val = df[col].sum() if col in df.columns else 0.0
    if modo == "Por hectárea":
        return val, val * hectareas
    else:
        return (val / hectareas if hectareas else 0.0), val

# ─────────────────────────────────────────────
# Estado inicial
# ─────────────────────────────────────────────
MODO_DEFAULT = "Por hectárea"
for key, default in [
    ("modo",                MODO_DEFAULT),
    ("insumos",             empty_table(MODO_DEFAULT)),
    ("mano_obra",           empty_table(MODO_DEFAULT)),
    ("otros",               empty_table(MODO_DEFAULT)),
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

    st.markdown("---")
    st.subheader("Navegación")
    st.markdown("""
- [Resumen ejecutivo](#resumen-ejecutivo)
- [Ingresar costos](#ingresar-costos)
- [Resultados](#resultados)
- [Punto de equilibrio](#punto-de-equilibrio)
- [Gráficas](#gr-ficas)
- [Escenarios](#escenarios)
- [Exportar PDF](#exportar-pdf)
""")

# ─────────────────────────────────────────────
# Calcular totales (desde session_state)
# ─────────────────────────────────────────────
modo                     = st.session_state.modo
produccion_total_kg      = st.session_state.produccion_total_kg
precio_venta_kg          = st.session_state.precio_venta_kg

ins_ha,   ins_temp   = category_totals("insumos",   modo, hectareas)
mano_ha,  mano_temp  = category_totals("mano_obra", modo, hectareas)
otros_ha, otros_temp = category_totals("otros",     modo, hectareas)

total_ha        = ins_ha + mano_ha + otros_ha
total_temporada = ins_temp + mano_temp + otros_temp

costo_por_kg   = total_temporada / produccion_total_kg if produccion_total_kg > 0 else 0.0
ingreso_total  = produccion_total_kg * precio_venta_kg
margen_total   = ingreso_total - total_temporada
margen_por_kg  = margen_total / produccion_total_kg if produccion_total_kg > 0 else 0.0
rendimiento_ha = produccion_total_kg / hectareas if hectareas > 0 else 0.0
margen_pct     = margen_total / ingreso_total * 100 if ingreso_total > 0 else 0.0

# ─────────────────────────────────────────────
# Título
# ─────────────────────────────────────────────
st.title("Calculadora de Costos Agrícolas v5")

# ─────────────────────────────────────────────
# 1. RESUMEN EJECUTIVO
# ─────────────────────────────────────────────
st.header("Resumen ejecutivo")

if total_temporada == 0:
    st.info("Ingresa costos en la sección siguiente para ver el resumen.")
else:
    r1, r2, r3, r4, r5, r6 = st.columns(6)
    r1.metric("Total por ha",       money(total_ha, moneda))
    r2.metric("Total temporada",    money(total_temporada, moneda))
    r3.metric("Costo por kg",       money(costo_por_kg, moneda) if produccion_total_kg > 0 else "—")
    r4.metric("Ingreso total",      money(ingreso_total, moneda) if precio_venta_kg > 0 else "—")
    r5.metric("Margen total",
              money(margen_total, moneda) if precio_venta_kg > 0 else "—",
              delta=f"{margen_pct:.1f}%" if precio_venta_kg > 0 else None,
              delta_color="normal" if margen_total >= 0 else "inverse")
    r6.metric("Rendimiento (kg/ha)", f"{rendimiento_ha:,.0f}" if produccion_total_kg > 0 else "—")

    if precio_venta_kg > 0:
        if margen_total >= 0:
            st.success(f"Operación **rentable** — margen {margen_pct:.1f}%")
        else:
            st.error(f"Operación **en pérdida** — margen {margen_pct:.1f}%")

st.markdown("---")

# ─────────────────────────────────────────────
# 2. INGRESAR COSTOS
# ─────────────────────────────────────────────
st.header("Ingresar costos")
st.caption(f"Modo: **{modo}**  ·  {hectareas:.1f} ha  ·  {moneda}")

col = COST_COL[modo]
tab1, tab2, tab3 = st.tabs(["Insumos", "Mano de obra", "Otros gastos"])

def render_tab(cat, caption, key):
    df = st.session_state[cat]
    if col not in df.columns:
        df = empty_table(modo)
    st.caption(caption)
    edited = st.data_editor(df, num_rows="dynamic", use_container_width=True, key=key)
    st.session_state[cat] = sanitize(edited, modo)

with tab1:
    render_tab("insumos",   "Fertilizantes, pesticidas, semillas, correctores…", "tbl_insumos")
with tab2:
    render_tab("mano_obra", "Cuadrillas, maquinaria, supervisión…",              "tbl_mano")
with tab3:
    render_tab("otros",     "Energía, agua, arrendamiento, transporte, seguros…","tbl_otros")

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

# ─────────────────────────────────────────────
# 3. RESULTADOS
# ─────────────────────────────────────────────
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

# ─────────────────────────────────────────────
# 4. PUNTO DE EQUILIBRIO
# ─────────────────────────────────────────────
st.header("Punto de equilibrio")

fig_pe = None

if precio_venta_kg > 0 and total_temporada > 0:
    pe_kg    = total_temporada / precio_venta_kg
    pe_kg_ha = pe_kg / hectareas if hectareas > 0 else 0.0

    pe1, pe2, pe3 = st.columns(3)
    pe1.metric("Producción mínima",       f"{pe_kg:,.0f} kg")
    pe2.metric("Rendimiento mínimo/ha",   f"{pe_kg_ha:,.0f} kg/ha")
    if produccion_total_kg > 0:
        exceso    = produccion_total_kg - pe_kg
        exceso_pct = exceso / pe_kg * 100
        pe3.metric("Margen de producción sobre PE",
                   f"{exceso:,.0f} kg",
                   delta=f"{exceso_pct:.1f}%",
                   delta_color="normal" if exceso >= 0 else "inverse")

    # Gráfica
    max_kg    = max(pe_kg * 2, produccion_total_kg * 1.2 if produccion_total_kg > 0 else pe_kg * 2)
    kg_range  = [i * max_kg / 100 for i in range(101)]

    fig_pe = go.Figure()
    fig_pe.add_trace(go.Scatter(
        x=kg_range, y=[total_temporada] * 101,
        mode="lines", name="Costo total (fijo)",
        line=dict(color="#E53935", width=2, dash="dash"),
    ))
    fig_pe.add_trace(go.Scatter(
        x=kg_range, y=[k * precio_venta_kg for k in kg_range],
        mode="lines", name="Ingreso",
        line=dict(color="#43A047", width=2),
    ))
    fig_pe.add_vline(x=pe_kg, line_dash="dot", line_color="#FB8C00",
                     annotation_text=f"PE: {pe_kg:,.0f} kg",
                     annotation_position="top right")
    if produccion_total_kg > 0:
        fig_pe.add_vline(x=produccion_total_kg, line_dash="dot", line_color="#1E88E5",
                         annotation_text=f"Producción actual: {produccion_total_kg:,.0f} kg",
                         annotation_position="top left")
    fig_pe.update_layout(
        title=f"Punto de equilibrio ({moneda})",
        xaxis_title="Producción (kg)",
        yaxis_title=f"Valor ({moneda})",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        hovermode="x unified",
    )
    st.plotly_chart(fig_pe, use_container_width=True)
else:
    st.info("Ingresa el precio de venta/kg y los costos (sidebar) para ver el punto de equilibrio.")

st.markdown("---")

# ─────────────────────────────────────────────
# 5. GRÁFICAS
# ─────────────────────────────────────────────
st.header("Gráficas")

fig_pie = None
fig_bar = None

if total_temporada > 0:
    categorias   = ["Insumos", "Mano de obra", "Otros"]
    valores_temp = [ins_temp, mano_temp, otros_temp]

    g1, g2 = st.columns(2)
    with g1:
        fig_pie = px.pie(
            names=categorias, values=valores_temp,
            title=f"Distribución de costos ({moneda})",
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        fig_pie.update_traces(textinfo="percent+label")
        st.plotly_chart(fig_pie, use_container_width=True)
    with g2:
        fig_bar = px.bar(
            x=categorias, y=valores_temp,
            labels={"x": "Categoría", "y": f"Costo ({moneda})"},
            title=f"Costos por categoría ({moneda})",
            color=categorias,
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        fig_bar.update_layout(showlegend=False)
        st.plotly_chart(fig_bar, use_container_width=True)
else:
    st.info("Ingresa costos para ver las gráficas.")

st.markdown("---")

# ─────────────────────────────────────────────
# 6. ESCENARIOS
# ─────────────────────────────────────────────
st.header("Escenarios")

def escenario_actual():
    return {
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
        st.session_state.escenarios[nombre_escenario] = escenario_actual()
        st.success(f"Escenario '{nombre_escenario}' guardado.")
    if st.session_state.escenarios:
        json_bytes = json.dumps(st.session_state.escenarios,
                                ensure_ascii=False, indent=2).encode("utf-8")
        st.download_button("Descargar todos (JSON)", data=json_bytes,
                           file_name="escenarios_costos.json", mime="application/json")

with sg2:
    st.subheader("Cargar")
    uploaded = st.file_uploader("Sube escenarios (.json)", type="json", key="upload_json")
    if uploaded:
        try:
            cargados = json.loads(uploaded.read().decode("utf-8"))
            st.session_state.escenarios.update(cargados)
            st.success(f"Se cargaron {len(cargados)} escenario(s).")
        except Exception as e:
            st.error(f"Error: {e}")
    if st.session_state.escenarios:
        sel = st.selectbox("Escenario a cargar",
                           ["— selecciona —"] + list(st.session_state.escenarios.keys()))
        if sel != "— selecciona —" and st.button("Cargar escenario"):
            esc = st.session_state.escenarios[sel]
            st.session_state.modo                = esc["modo"]
            st.session_state.insumos             = records_to_df(esc["insumos"],   esc["modo"])
            st.session_state.mano_obra           = records_to_df(esc["mano_obra"], esc["modo"])
            st.session_state.otros               = records_to_df(esc["otros"],     esc["modo"])
            st.session_state.produccion_total_kg = esc.get("produccion_total_kg", 0.0)
            st.session_state.precio_venta_kg     = esc.get("precio_venta_kg", 0.0)
            st.rerun()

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
            ("Cultivo",          a.get("cultivo", "—"),                       b.get("cultivo", "—")),
            ("Hectáreas",        str(a["hectareas"]),                          str(b["hectareas"])),
            ("Moneda",           a["moneda"],                                  b["moneda"]),
            ("Total por ha",     money(a["total_ha"],        a["moneda"]),     money(b["total_ha"],        b["moneda"])),
            ("Total temporada",  money(a["total_temporada"], a["moneda"]),     money(b["total_temporada"], b["moneda"])),
            ("Costo por kg",     money(a["costo_por_kg"],    a["moneda"]),     money(b["costo_por_kg"],    b["moneda"])),
            ("Margen total",     money(a["margen_total"],    a["moneda"]),     money(b["margen_total"],    b["moneda"])),
        ]
        st.dataframe(pd.DataFrame(filas, columns=["Indicador", esc_a, esc_b]),
                     use_container_width=True, hide_index=True)
        fig_cmp = go.Figure([
            go.Bar(name=esc_a, x=["Total temporada", "Margen total"],
                   y=[a["total_temporada"], a["margen_total"]], marker_color="#4CAF50"),
            go.Bar(name=esc_b, x=["Total temporada", "Margen total"],
                   y=[b["total_temporada"], b["margen_total"]], marker_color="#2196F3"),
        ])
        fig_cmp.update_layout(barmode="group", title="Comparación de KPIs")
        st.plotly_chart(fig_cmp, use_container_width=True)
    else:
        st.info("Selecciona dos escenarios diferentes para comparar.")

st.markdown("---")

# ─────────────────────────────────────────────
# 7. EXPORTAR PDF
# ─────────────────────────────────────────────
st.header("Exportar PDF")

def fig_to_image(fig):
    try:
        img_bytes = pio.to_image(fig, format="png", width=700, height=350, scale=2)
        return ImageReader(io.BytesIO(img_bytes))
    except Exception:
        return None

def draw_pdf(buffer):
    c = rl_canvas.Canvas(buffer, pagesize=A4)
    W, H = A4
    x0, y0 = 2*cm, 2*cm
    y = H - y0

    def newline(txt="", dy=14, size=11, bold=False, color=colors.black):
        nonlocal y
        if y < y0 + 2*cm:
            c.showPage()
            y = H - y0
        c.setFillColor(color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x0, y, str(txt))
        y -= dy

    def embed_fig(fig, img_h=8*cm):
        nonlocal y
        if fig is None:
            return
        img = fig_to_image(fig)
        if img is None:
            newline("  [Gráfica omitida — ejecuta: pip install kaleido]",
                    size=9, color=colors.gray)
            return
        img_w = W - 2*x0
        if y - img_h < y0 + 1*cm:
            c.showPage()
            y = H - y0
        c.drawImage(img, x0, y - img_h, width=img_w, height=img_h, preserveAspectRatio=True)
        y -= img_h + 0.4*cm

    # Encabezado
    newline("Calculadora de Costos Agrícolas — Reporte", size=16, bold=True, dy=20)
    newline(f"Escenario: {nombre_escenario}", bold=True)
    newline(f"Fecha: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}")
    newline(f"Cultivo: {cultivo or '—'} | Moneda: {moneda} | Hectáreas: {hectareas}")
    newline(f"Modo de captura: {modo}")
    newline(dy=8)

    # Resumen ejecutivo
    newline("Resumen ejecutivo", bold=True, size=13, dy=16)
    newline(f"  Total por ha:       {money(total_ha, moneda)}")
    newline(f"  Total temporada:    {money(total_temporada, moneda)}", bold=True)
    newline(f"  Costo por kg:       {money(costo_por_kg, moneda)}" if produccion_total_kg > 0 else "  Costo por kg: —")
    newline(f"  Ingreso total:      {money(ingreso_total, moneda)}" if precio_venta_kg > 0 else "  Ingreso total: —")
    color_margen = colors.green if margen_total >= 0 else colors.red
    if precio_venta_kg > 0:
        newline(f"  Margen total:       {money(margen_total, moneda)} ({margen_pct:.1f}%)",
                bold=True, color=color_margen)
    newline(dy=8)

    # Detalle por categoría
    col_val = COST_COL[modo]
    def dump_table(title, df):
        newline(title, bold=True, dy=16)
        for _, row in df.iterrows():
            concept = str(row.get("Concepto", "")).strip()
            if not concept:
                continue
            val   = float(row.get(col_val, 0.0))
            notes = str(row.get("Notas", "")).strip()
            line  = f"  • {concept}: {money(val, moneda)}"
            if notes:
                line += f"  [{notes}]"
            newline(line)
        newline(dy=4)

    newline("Detalle de costos", bold=True, size=13, dy=16)
    dump_table("Insumos", st.session_state.insumos)
    dump_table("Mano de obra", st.session_state.mano_obra)
    dump_table("Otros gastos", st.session_state.otros)

    # Punto de equilibrio
    if precio_venta_kg > 0 and total_temporada > 0:
        pe_kg = total_temporada / precio_venta_kg
        newline("Punto de equilibrio", bold=True, size=13, dy=16)
        newline(f"  Producción mínima:        {pe_kg:,.0f} kg")
        newline(f"  Rendimiento mínimo/ha:    {pe_kg/hectareas:,.0f} kg/ha")
        if produccion_total_kg > 0:
            exceso = produccion_total_kg - pe_kg
            newline(f"  Margen sobre PE:          {exceso:,.0f} kg ({exceso/pe_kg*100:.1f}%)",
                    color=colors.green if exceso >= 0 else colors.red)
        newline(dy=8)

    # Gráficas
    if total_temporada > 0 and any(f is not None for f in [fig_pie, fig_bar, fig_pe]):
        c.showPage()
        y = H - y0
        newline("Gráficas", bold=True, size=13, dy=18)
        embed_fig(fig_pie)
        embed_fig(fig_bar)
        if fig_pe is not None:
            embed_fig(fig_pe)

    c.showPage()
    c.save()

nombre_pdf = st.text_input("Nombre del archivo PDF",
                            value=f"{nombre_escenario}_costos.pdf")
if st.button("Generar PDF"):
    buf = io.BytesIO()
    draw_pdf(buf)
    st.download_button("Descargar PDF", data=buf.getvalue(),
                       file_name=nombre_pdf, mime="application/pdf")

st.caption("Para incluir gráficas en el PDF: `pip install kaleido`")
st.caption("© 2025 Hydrobit — Este reporte es informativo y no sustituye un análisis financiero formal.")
