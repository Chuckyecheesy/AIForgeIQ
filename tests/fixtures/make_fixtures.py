from datetime import datetime
from pathlib import Path


def _write_pdf(target_dir: Path, filename: str, pages: list[list[str]]) -> Path:
    from fpdf import FPDF

    target_dir.mkdir(parents=True, exist_ok=True)
    pdf = FPDF()
    pdf.set_creator("AIForgeIQ synthetic test fixtures")
    pdf.set_creation_date(datetime(2026, 1, 1))
    for lines in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        for line in lines:
            pdf.multi_cell(0, 6, line)
    path = target_dir / filename
    pdf.output(str(path))
    return path


def make_product_spec_sheet_pdf(target_dir: Path) -> Path:
    return _write_pdf(
        target_dir,
        "product_spec_sheet.pdf",
        [
            [
                "AIForgeIQ SYNTHETIC FIXTURE - AMB-230 product specification",
                "Not real product data - clearly labeled synthetic fixture",
                "Product: TIG-welded aluminium sensor bracket AMB-230",
                "Net mass: 1.42 kg",
                "Drawing revision: AMB-230-D01 Rev A",
                "Material: 6061-T6 aluminium angle 50x50x6",
            ],
            [
                "AIForgeIQ SYNTHETIC FIXTURE - AMB-230 specification page 2",
                "Material: 6061-T651 aluminium plate 6 mm",
                "Welding process: TIG weld per routing",
                "Filler metal: ER4043",
            ],
        ],
    )


def make_supplier_declaration_v1_pdf(target_dir: Path) -> Path:
    return _write_pdf(
        target_dir,
        "supplier_declaration_v1.pdf",
        [
            [
                "AIForgeIQ SYNTHETIC FIXTURE - Supplier declaration v1",
                "Not real product data - clearly labeled synthetic fixture",
                "Supplier: Alumarel Demo Materials Inc. (Example)",
                "Declaration version 1, 2026",
                "Recycled aluminium content: 35 % (supplier typical value)",
                "Carbon footprint: 2.1 kg CO2e/kg (typical)",
            ]
        ],
    )


def make_french_fiche_pdf(target_dir: Path) -> Path:
    return _write_pdf(
        target_dir,
        "french_fiche.pdf",
        [
            [
                "Fiche technique synthétique - fixture AIForgeIQ",
                "Donnée synthétique - fixture étiquetée",
                "Teneur en aluminium recyclé : 35 %",
                "Alliage : 6061-T6",
            ]
        ],
    )


def make_blank_scan_pdf(target_dir: Path) -> Path:
    return _write_pdf(target_dir, "blank_scan.pdf", [[]])


def make_manufacturing_record_xlsx(target_dir: Path) -> Path:
    from datetime import datetime

    from openpyxl import Workbook

    target_dir.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "AMB-230"
    ws["A1"] = "Part"
    ws["B1"] = "Net mass (kg)"
    ws["C1"] = "Process"
    ws["A2"] = "AMB-230"
    ws["B2"] = "1.42"
    ws["C2"] = "TIG weld"
    ws2 = wb.create_sheet("AMB-210")
    ws2["A1"] = "Part"
    ws2["A2"] = "AMB-210"
    ws2["B2"] = "2.30"
    wb.properties.creator = "AIForgeIQ synthetic test fixtures"
    wb.properties.created = datetime(2026, 1, 1)
    path = target_dir / "manufacturing_record.xlsx"
    wb.save(path)
    return path


def make_mock_webpage_html(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    content = (
        "<!doctype html><html><head><title>AMB-230</title>"
        "<style>body{color:red} /* this-css-should-not-be-visible-987654321 */</style></head>"
        "<body><h1>AMB-230 aluminium sensor bracket</h1>"
        "<p>Demo mock product page for the Avonbrook corpus. Net mass 1.42 kg.</p>"
        "<script>var invisible='this-script-should-not-be-visible-1234567890';</script>"
        "</body></html>"
    )
    path = target_dir / "mock_webpage.html"
    path.write_text(content, encoding="utf-8")
    return path


def make_plaintext_notes_txt(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    content = (
        "AIForgeIQ synthetic plaintext fixture\n"
        "Bracket adjustment jig notes for the quality team\n"
        "Not real product data\n"
    )
    path = target_dir / "plaintext_notes.txt"
    path.write_text(content, encoding="utf-8")
    return path


def make_all(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    make_product_spec_sheet_pdf(target_dir)
    make_supplier_declaration_v1_pdf(target_dir)
    make_french_fiche_pdf(target_dir)
    make_blank_scan_pdf(target_dir)
    make_manufacturing_record_xlsx(target_dir)
    make_mock_webpage_html(target_dir)
    make_plaintext_notes_txt(target_dir)
    return target_dir
