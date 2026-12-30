"""Extract rendered page images from BHD-6.4 QA report PDFs into BHD-6.4_image/."""
from pathlib import Path
import pypdfium2 as pdfium


def main():
    out_dir = Path("BHD-6.4_image")
    out_dir.mkdir(parents=True, exist_ok=True)

    pdf_names = [
        "mumbai_qa_report.pdf",
        "jaipur_qa_report.pdf",
        "shimla_qa_report.pdf",
        "madurai_qa_report.pdf",
        "broken_test_city_qa_report.pdf",
    ]

    scale = 200.0 / 72.0  # 200 DPI
    saved = 0

    for name in pdf_names:
        candidates = [Path("qa_reports") / name, Path(name)]
        src = next((p for p in candidates if p.exists()), None)
        if src is None:
            print(f"[SKIP] Missing {name} in qa_reports/ and current folder.")
            continue

        doc = pdfium.PdfDocument(str(src))
        for page_idx in range(len(doc)):
            bitmap = doc[page_idx].render(scale=scale)
            img = bitmap.to_pil()
            out_file = out_dir / f"{src.stem}_p{page_idx + 1}.png"
            img.save(out_file, format="PNG")
            print(f"[OK] {src} -> {out_file}")
            saved += 1

    print(f"\nSaved {saved} image(s) in {out_dir.resolve()}")


if __name__ == "__main__":
    main()
