import fitz  # PyMuPDF
from pathlib import Path

pdf_path = Path("BHD-5.2_baseline-v0-2.pdf")
out_dir = Path("report_images")
out_dir.mkdir(exist_ok=True)

doc = fitz.open(pdf_path)

# First inspect and extract every embedded image by page order
extracted = []
for page_idx, page in enumerate(doc, start=1):
    images = page.get_images(full=True)
    print(f"Page {page_idx}: found {len(images)} image(s)")
    for img_idx, img in enumerate(images, start=1):
        xref = img[0]
        base_image = doc.extract_image(xref)
        ext = base_image["ext"]
        img_bytes = base_image["image"]
        raw_name = out_dir / f"page{page_idx}_img{img_idx}.{ext}"
        raw_name.write_bytes(img_bytes)
        extracted.append(raw_name)
        print(f"  Saved {raw_name} ({base_image['width']}x{base_image['height']})")

# Map extracted images in order to the LaTeX filenames
target_names = [
    "estimated_vs_reference.png",   # Page 2
    "residual_error_by_class.png",  # Page 3
    "jaipur_spatial_error.png",     # Page 4 (top-left)
    "madurai_spatial_error.png",    # Page 4 (top-right)
    "mumbai_spatial_error.png",     # Page 4 (bottom-left)
    "shimla_spatial_error.png",     # Page 4 (bottom-right)
]

if len(extracted) == len(target_names):
    for src, dst_name in zip(extracted, target_names):
        dst = out_dir / dst_name
        # Convert/save cleanly as PNG via fitz.Pixmap
        pix = fitz.Pixmap(src)
        if pix.n - pix.alpha > 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        pix.save(str(dst))
        print(f"Mapped -> {dst}")
else:
    print(f"\nExtracted {len(extracted)} images total in '{out_dir}/'. Rename any extra/cropped sub-images to match: {target_names}")
