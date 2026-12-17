import json
import os
from pathlib import Path
import streamlit as st
from dotenv import load_dotenv
from social_publisher import dispatch_asset_everywhere

load_dotenv()
st.set_page_config(page_title="Content Factory", layout="wide")

st.title("Content Factory")
st.caption("Review rendered PDFs and slides, edit platform copy, and publish.")

output_root = Path("output")
if not output_root.exists() or not any(output_root.iterdir()):
    st.info("No local asset packs found. Run `python pipeline.py --local` or inspect your Google Drive output folder.")
    st.stop()

folders = sorted([p for p in output_root.iterdir() if p.is_dir()], reverse=True)
selected_folder = st.sidebar.selectbox("Select Asset Pack", folders, format_func=lambda p: p.name)

json_file = selected_folder / "00_asset_pack.json"
pack_data = json.loads(json_file.read_text(encoding="utf-8"))

st.sidebar.markdown("---")
pdf_file = selected_folder / "02_linkedin_carousel.pdf"
if pdf_file.exists():
    st.sidebar.download_button(
        label="Download LinkedIn Carousel PDF",
        data=pdf_file.read_bytes(),
        file_name=f"{selected_folder.name}_carousel.pdf",
        mime="application/pdf",
    )

tab_copy, tab_slides = st.tabs([
    "1. Edit Platform Copy",
    "2. Preview Carousel Slides",
])

with tab_copy:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("LinkedIn Flagship Post")
        li_file = selected_folder / "01_linkedin_post.md"
        li_text = st.text_area("LinkedIn Draft", value=li_file.read_text(encoding="utf-8"), height=320)

        st.subheader("X / Twitter Thread")
        x_file = selected_folder / "04_x_thread.txt"
        x_text = st.text_area("X Thread Draft", value=x_file.read_text(encoding="utf-8"), height=220)

    with col2:
        st.subheader("Instagram Caption")
        ig_file = selected_folder / "03_instagram_caption.txt"
        ig_default = ig_file.read_text(encoding="utf-8")
        ig_text = st.text_area("Instagram Draft", value=ig_default, height=220)

        st.subheader("Facebook Page Post")
        fb_file = selected_folder / "06_facebook_post.txt"
        fb_default = fb_file.read_text(encoding="utf-8") if fb_file.exists() else ig_default
        fb_text = st.text_area("Facebook Draft", value=fb_default, height=220)

        st.subheader("Actions")
        if st.button("Save Edits to Disk", type="secondary"):
            li_file.write_text(li_text, encoding="utf-8")
            ig_file.write_text(ig_text, encoding="utf-8")
            fb_file.write_text(fb_text, encoding="utf-8")
            x_file.write_text(x_text, encoding="utf-8")
            st.success("All text edits saved.")

        if st.button("Publish Now to Configured Platforms", type="primary"):
            tweets = [t.strip() for t in x_text.split("---") if t.strip()]
            slide_dir = selected_folder / "03_instagram_slides"
            local_slides = sorted(slide_dir.glob("slide_*.jpg")) or sorted(slide_dir.glob("slide_*.png"))
            payload = {
                "folder": selected_folder.name,
                "hook_title": pack_data.get("hook_title"),
                "linkedin_post": li_text,
                "instagram_caption": ig_text,
                "facebook_post": fb_text,
                "x_thread": tweets,
                "pdf_path": str(pdf_file.resolve()),
                "slide_direct_urls": [],
                "slide_paths": [str(p.resolve()) for p in local_slides],
            }
            res = dispatch_asset_everywhere(payload)
            st.json(res)

with tab_slides:
    ig_slides = sorted((selected_folder / "03_instagram_slides").glob("slide_*.jpg")) or sorted(
        (selected_folder / "03_instagram_slides").glob("slide_*.png")
    )
    if ig_slides:
        cols = st.columns(4)
        for idx, img_path in enumerate(ig_slides):
            with cols[idx % 4]:
                st.image(str(img_path), caption=img_path.name, use_container_width=True)
