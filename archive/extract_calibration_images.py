import fitz  # PyMuPDF
from pathlib import Path

pdf_path = Path(r"C:\obh\work\outputs\bhd_5_2\submit\BHD-5.2_baseline_v0.2.pdf")
out_dir = Path("report_images")
out_dir.mkdir(parents=True, exist_ok=True)

doc = fitz.open(pdf_path)

# Extract embedded images in page order
extracted = []
for page_idx, page in enumerate(doc, start=1):
    images = page.get_images(full=True)
    print(f"Page {page_idx}: {len(images)} embedded image(s)")
    for img_idx, img in enumerate(images, start=1):
        xref = img[0]
        base = doc.extract_image(xref)
        pix = fitz.Pixmap(base["image"])
        if pix.n - pix.alpha > 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        raw_out = out_dir / f"raw_p{page_idx}_{img_idx}.png"
        pix.save(str(raw_out))
        extracted.append(raw_out)

target_names = [
    "estimated_vs_reference.png",
    "residual_error_by_class.png",
    "jaipur_spatial_error.png",
    "madurai_spatial_error.png",
    "mumbai_spatial_error.png",
    "shimla_spatial_error.png",
]

if len(extracted) == len(target_names):
    for src, dst_name in zip(extracted, target_names):
        dst = out_dir / dst_name
        src.replace(dst)
        print(f"Saved -> {dst}")
else:
    print(f"Extracted {len(extracted)} images in '{out_dir}'. Falling back to 300 DPI page/quadrant crops...")
    for p_idx, fname in [(1, "estimated_vs_reference.png"), (2, "residual_error_by_class.png")]:
        doc[p_idx].get_pixmap(dpi=300).save(str(out_dir / fname))
    p4 = doc[3]
    r = p4.rect
    mx, my = r.width / 2, r.height / 2
    clips = {
        "jaipur_spatial_error.png": fitz.Rect(0, 0, mx, my),
        "madurai_spatial_error.png": fitz.Rect(mx, 0, r.width, my),
        "mumbai_spatial_error.png": fitz.Rect(0, my, mx, r.height),
        "shimla_spatial_error.png": fitz.Rect(mx, my, r.width, r.height),
    }
    for fname, clip in clips.items():
        p4.get_pixmap(dpi=300, clip=clip).save(str(out_dir / fname))
        print(f"Saved -> {out_dir / fname}")
