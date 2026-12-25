# -*- coding: utf-8 -*-
"""将《低压台区线损双侧对称计量与边界感知自适应降频技术解决方案.md》与 5 张高清图生成规范排版的 Word DOCX。"""

import os
import re
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

DOC_DIR = r"C:\Users\LENOVO\.gemini\antigravity\scratch\taqu-line-loss-solution\03_solution_doc"
MD_PATH = os.path.join(DOC_DIR, "低压台区线损双侧对称计量与边界感知自适应降频技术解决方案.md")
DOCX_PATH = os.path.join(DOC_DIR, "低压台区线损双侧对称计量与边界感知自适应降频技术解决方案.docx")


def set_font(run, name="微软雅黑", size_pt=10.5, bold=False, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size_pt)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor(*color)


def shade_cell(cell, hex_color):
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def set_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="8" w:space="0" w:color="174EA6"/>'
        '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="174EA6"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        '</w:tblBorders>'
    )
    tblPr.append(borders)


def add_rich_text(p, text, base_size=10.5, color=(26, 35, 50)):
    # 清理 Markdown 链接 [label](url) -> label，简单格式化 **bold** 与 `code`
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    # 常见 LaTeX 符号友好化显示（保持清晰可读）
    repls = {
        r"$\Delta E_{\mathrm{bnd}}(d)$": "ΔE_bnd(d)",
        r"$P^+(t)$": "P⁺(t)",
        r"$P^-(t)$": "P⁻(t)",
        r"$\sigma_{\mathrm{hw}}$": "σ_hw",
        r"$N_{\mathrm{eff}}$": "N_eff",
        r"$\lambda_0$": "λ₀",
        r"$|\varepsilon_{c,\mathrm{bnd}}(t)|$": "|ε_c,bnd(t)|",
        r"$|\hat{\lambda}_d - \lambda_0| \le \max(\Delta\lambda_{\mathrm{dyn}}, \tau_{1\mathrm{d}})$": "|λ̂_d − λ₀| ≤ max(Δλ_dyn, τ_1d)",
        r"$\hat{\lambda}_{3\mathrm{d}} = (\sum E_s - \sum E_c)/\sum E_s$": "λ̂_3d = (ΣE_s − ΣE_c) / ΣE_s",
        r"$|\hat{\lambda}_{3\mathrm{d}} - \lambda_0| \le \tau_{3\mathrm{d}}$": "|λ̂_3d − λ₀| ≤ τ_3d",
        r"$t = dT$": "t = d·T",
        r"$I_d$": "I_d",
        r"$I_{\mathrm{T},d}^{\mathrm{block}}$": "I_T,d^block",
        r"$M$": "M",
        r"$M-1$": "M−1",
        r"$1/M$": "1/M",
        r"$T+h/2$": "T + h/2",
        r"$|\hat{e}_d| = |\Delta E_{\mathrm{bnd}}(d)-\Delta E_{\mathrm{bnd}}(d+1)|/E_{\mathrm{local}}$": "|ê_d| = |ΔE_bnd(d) − ΔE_bnd(d+1)| / E_local",
        r"$|\hat{e}_d| > \delta$": "|ê_d| > δ",
        r"$[1\text{h},23\text{h}]$": "[1h, 23h]",
        r"$[0.5\text{h},23.5\text{h}]$": "[0.5h, 23.5h]",
        r"$[0,1\text{h}]$": "[0, 1h]",
        r"$[23\text{h},24\text{h}]$": "[23h, 24h]",
        r"$e_{\mathrm{area}} = \sum_j (\Delta E_{\mathrm{bnd},j}(d) - \Delta E_{\mathrm{bnd},j}(d+1))$": "e_area = Σ_j [ΔE_bnd,j(d) − ΔE_bnd,j(d+1)]",
        r"$|e_{\mathrm{area}}|/E_c > \delta_{\mathrm{area}}$": "|e_area| / E_c > δ_area",
    }
    for k, v in repls.items():
        text = text.replace(k, v)
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            r = p.add_run(tok[2:-2])
            set_font(r, size_pt=base_size, bold=True, color=color)
        elif tok.startswith("`") and tok.endswith("`"):
            r = p.add_run(tok[1:-1])
            set_font(r, name="Consolas", size_pt=base_size - 0.5, bold=False, color=(15, 76, 129))
        else:
            r = p.add_run(tok)
            set_font(r, size_pt=base_size, bold=False, color=color)


def main():
    with open(MD_PATH, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.9)
        sec.right_margin = Inches(0.9)
        hdr = sec.header.paragraphs[0]
        hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hr = hdr.add_run("低压台区线损双侧对称计量与边界感知自适应降频技术解决方案（TS-TQLL-2026-V1.0）")
        set_font(hr, size_pt=8.5, color=(100, 116, 139))

    # 封面标题区
    p_tag = doc.add_paragraph()
    p_tag.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_tag.paragraph_format.space_before = Pt(36)
    rt = p_tag.add_run("新型电力系统低压配网精益计量工程技术方案书")
    set_font(rt, size_pt=12, bold=True, color=(23, 78, 166))

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(12)
    p_title.paragraph_format.space_after = Pt(18)
    r_main = p_title.add_run("低压台区线损双侧对称计量与\n边界感知自适应降频技术解决方案")
    set_font(r_main, size_pt=22, bold=True, color=(15, 41, 74))

    # 提取元数据行写入封面卡片表格
    meta_rows = []
    idx = 0
    while idx < len(lines) and not lines[idx].startswith("## "):
        ln = lines[idx].strip()
        if ln.startswith("- **"):
            m = re.match(r"-\s*\*\*([^*]+)\*\*[：:]\s*(.*)", ln)
            if m:
                meta_rows.append((m.group(1), m.group(2)))
        idx += 1

    if meta_rows:
        tbl_m = doc.add_table(rows=len(meta_rows), cols=2)
        tbl_m.alignment = WD_TABLE_ALIGNMENT.CENTER
        set_table_borders(tbl_m)
        for ri, (k, v) in enumerate(meta_rows):
            c0, c1 = tbl_m.rows[ri].cells[0], tbl_m.rows[ri].cells[1]
            c0.width = Inches(1.8)
            c1.width = Inches(4.7)
            shade_cell(c0, "EFF6FF")
            p0 = c0.paragraphs[0]
            r0 = p0.add_run(k)
            set_font(r0, size_pt=10, bold=True, color=(23, 78, 166))
            p1 = c1.paragraphs[0]
            add_rich_text(p1, v, base_size=10)

    doc.add_page_break()

    # 块公式映射（友好排版展示）
    formula_display = {
        r"$$\Delta E_{\mathrm{bnd}}(d) = \frac{1}{2}\left(\int_{dT - h/2}^{dT} P_{\mathrm{ref}}(t)\,\mathrm{d}t - \int_{dT}^{dT + h/2} P_{\mathrm{ref}}(t)\,\mathrm{d}t\right)$$":
            "ΔE_bnd(d) = (1/2) · [ ∫_{dT−h/2}^{dT} P_ref(t) dt − ∫_{dT}^{dT+h/2} P_ref(t) dt ]     (式 3-1)",
        r"$$I_d \equiv I_{\mathrm{T}, d}^{\mathrm{block}} - \Delta E_{\mathrm{bnd}}(d) + \Delta E_{\mathrm{bnd}}(d+1)$$":
            "I_d ≡ I_T,d^block − ΔE_bnd(d) + ΔE_bnd(d+1)     (式 3-2)",
        r"$$\sum_{d=1}^{M}\left(I_{\mathrm{T}, d}^{\mathrm{block}} - I_d\right) \equiv \Delta E_{\mathrm{bnd}}(1) - \Delta E_{\mathrm{bnd}}(M+1)$$":
            "Σ_{d=1}^{M} ( I_T,d^block − I_d ) ≡ ΔE_bnd(1) − ΔE_bnd(M+1)     (式 3-3 跨日严格抵消)",
        r"$$\Delta\lambda_{\mathrm{dyn}}(t) = \sqrt{\Delta\lambda_{\mathrm{quad}}^2(t) + \sigma_{\mathrm{hw}}^2}$$":
            "Δλ_dyn(t) = √( Δλ_quad²(t) + σ_hw² )     (式 3-5)",
    }

    # 逐行解析正文
    i = idx
    while i < len(lines):
        ln = lines[i].strip()
        if not ln or ln == "---":
            i += 1
            continue

        # 标题
        if ln.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(14)
            p.paragraph_format.space_after = Pt(6)
            r = p.add_run(ln[3:].strip())
            set_font(r, size_pt=14, bold=True, color=(15, 41, 74))
            i += 1
            continue
        if ln.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(4)
            r = p.add_run(ln[4:].strip())
            set_font(r, size_pt=11.5, bold=True, color=(23, 78, 166))
            i += 1
            continue

        # 图片 ![caption](path)
        m_img = re.match(r"!\[([^\]]+)\]\(([^\)]+)\)", ln)
        if m_img:
            cap, rel_p = m_img.group(1), m_img.group(2)
            abs_p = os.path.normpath(os.path.join(DOC_DIR, rel_p))
            if os.path.exists(abs_p):
                p_pic = doc.add_paragraph()
                p_pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_pic.paragraph_format.space_before = Pt(6)
                p_pic.add_run().add_picture(abs_p, width=Inches(6.35))
                p_cap = doc.add_paragraph()
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_cap.paragraph_format.space_after = Pt(8)
                rc = p_cap.add_run(cap)
                set_font(rc, size_pt=9, bold=True, color=(71, 85, 105))
            i += 1
            continue

        # 表格
        if ln.startswith("|"):
            t_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                t_lines.append(lines[i].strip())
                i += 1
            parsed = []
            for tl in t_lines:
                cells = [c.strip() for c in tl.strip("|").split("|")]
                if all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                    continue
                parsed.append(cells)
            if parsed:
                ncols = len(parsed[0])
                tbl = doc.add_table(rows=len(parsed), cols=ncols)
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                set_table_borders(tbl)
                for ri, row_vals in enumerate(parsed):
                    for ci in range(min(ncols, len(row_vals))):
                        cell = tbl.rows[ri].cells[ci]
                        p_c = cell.paragraphs[0]
                        p_c.paragraph_format.space_before = Pt(3)
                        p_c.paragraph_format.space_after = Pt(3)
                        if ri == 0:
                            shade_cell(cell, "174EA6")
                            add_rich_text(p_c, row_vals[ci], base_size=9, color=(255, 255, 255))
                            for run in p_c.runs:
                                run.bold = True
                        else:
                            if ri % 2 == 0:
                                shade_cell(cell, "F8FAFC")
                            add_rich_text(p_c, row_vals[ci], base_size=8.8)
                doc.add_paragraph().paragraph_format.space_after = Pt(2)
            continue

        # 块公式 $$...$$
        if ln.startswith("$$") and ln.endswith("$$"):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            disp = formula_display.get(ln)
            if disp is None:
                disp = "Δλ_quad(t) = max( q_LOAO,95·√(max(1, max(N_ref,15)/N_eff)), k_bnd,95·|ε_c,bnd(t)| ) [冷启动]  |  max( q_self,95·(1+1.5/√n_hist), 0.85·k_bnd,95·|ε_c,bnd(t)| ) [自标定]   (式 3-4)"
            r = p.add_run(disp)
            set_font(r, name="Cambria Math", size_pt=10, bold=False, color=(15, 41, 74))
            i += 1
            continue

        # 引用块 >
        if ln.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            add_rich_text(p, ln[2:].strip(), base_size=9.5, color=(15, 76, 129))
            i += 1
            continue

        # 列表项或正文段落
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.25
        if re.match(r"^(\d+\.\s+|-\s+)", ln):
            p.paragraph_format.left_indent = Inches(0.2)
            add_rich_text(p, ln, base_size=10)
        else:
            add_rich_text(p, ln, base_size=10)
        i += 1

    doc.save(DOCX_PATH)
    print(f"Generated Solution DOCX: {DOCX_PATH} ({os.path.getsize(DOCX_PATH)/1024:.1f} KB)")


if __name__ == "__main__":
    main()
