"""Crop histogram-only PNGs from BHD-6.4 QA PDFs into BHD-6.4_image/ and zip them."""
import os, zipfile
from pathlib import Path
import pypdfium2 as pdfium

pdfs = [
    ("mumbai_qa_report.pdf", "mumbai_histogram.png"),
    ("jaipur_qa_report.pdf", "jaipur_histogram.png"),
    ("shimla_qa_report.pdf", "shimla_histogram.png"),
    ("madurai_qa_report.pdf", "madurai_histogram.png"),
    ("broken_test_city_qa_report.pdf", "broken_test_city_histogram.png"),
]

out_dir = Path("BHD-6.4_image")
out_dir.mkdir(parents=True, exist_ok=True)

with zipfile.ZipFile("BHD-6.4_histograms.zip", "w", zipfile.ZIP_DEFLATED) as zf:
    for pdf_name, out_name in pdfs:
        src = next((p for p in [Path("qa_reports") / pdf_name, Path(pdf_name)] if p.exists()), None)
        if not src:
            print(f"[SKIP] Missing {pdf_name}")
            continue
        doc = pdfium.PdfDocument(str(src))
        img = doc[0].render(scale=2).to_pil()
        w, h = img.size
        cropped = img.crop((0, int(h * 0.485), w, int(h * 0.935)))
        out_path = out_dir / out_name
        cropped.save(out_path, format="PNG")
        zf.write(out_path, arcname=f"BHD-6.4_image/{out_name}")
        print(f"[OK] {out_path} ({cropped.size[0]}x{cropped.size[1]})")

print("Done -> BHD-6.4_histograms.zip")
