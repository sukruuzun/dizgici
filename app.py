#!/usr/bin/env python3
import json
import re
import shutil
import tempfile
from pathlib import Path

from flask import Flask, render_template, request, send_file
from werkzeug.utils import secure_filename

from generate_question_pdf import create_pdf_from_sections, safe_text


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
UPLOAD_DIR = BASE_DIR / "uploads"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def slugify(value):
    text = safe_text(value).strip() or "deneme_sinavi"
    slug = re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü]+", "_", text, flags=re.UNICODE).strip("_")
    return slug or "deneme_sinavi"


def load_uploaded_manifest(upload_file, section_dir):
    filename = secure_filename(upload_file.filename or "manifest.json")
    if not filename.lower().endswith(".json"):
        raise ValueError(f"{upload_file.filename} bir JSON manifest dosyası değil.")

    manifest_path = section_dir / filename
    upload_file.save(manifest_path)

    with manifest_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    if not isinstance(data.get("sorular"), list):
        raise ValueError(f"{upload_file.filename} içinde 'sorular' listesi bulunamadı.")

    return data, manifest_path.parent


def safe_relative_upload_path(filename):
    raw_parts = safe_text(filename).replace("\\", "/").split("/")
    parts = [secure_filename(part) for part in raw_parts if part and part not in {".", ".."}]
    parts = [part for part in parts if part]
    if not parts:
        return None
    return Path(*parts)


def save_uploaded_assets(upload_files, section_dir):
    assets_by_name = {}
    for upload_file in upload_files:
        if not upload_file or not upload_file.filename:
            continue

        relative_path = safe_relative_upload_path(upload_file.filename)
        if relative_path is None or relative_path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue

        target_path = section_dir / relative_path
        target_path.parent.mkdir(parents=True, exist_ok=True)
        upload_file.save(target_path)
        assets_by_name[target_path.name] = target_path
    return assets_by_name


def required_image_paths(data):
    paths = []
    for question in data.get("sorular") or []:
        if question.get("gorsel_yolu"):
            paths.append(safe_text(question.get("gorsel_yolu")))

        for block in question.get("question_content") or []:
            if block.get("type") == "image" and block.get("path"):
                paths.append(safe_text(block.get("path")))

        for blocks in (question.get("choice_contents") or {}).values():
            for block in blocks or []:
                if block.get("type") == "image" and block.get("path"):
                    paths.append(safe_text(block.get("path")))
    return paths


def copy_assets_to_required_paths(data, section_dir, assets_by_name):
    for raw_path in required_image_paths(data):
        relative_path = safe_relative_upload_path(raw_path)
        if relative_path is None:
            continue

        expected_path = section_dir / relative_path
        if expected_path.exists():
            continue

        source_path = assets_by_name.get(expected_path.name)
        if not source_path:
            continue

        expected_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, expected_path)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/generate")
def generate():
    exam_title = safe_text(request.form.get("exam_title")).strip() or "Deneme Sınavı"
    section_count = int(request.form.get("section_count") or 0)
    sections = []

    if section_count < 1:
        return render_template("index.html", error="En az bir bölüm eklemelisin."), 400

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=UPLOAD_DIR) as tmp:
        tmp_dir = Path(tmp)
        for index in range(section_count):
            section_title = safe_text(request.form.get(f"section_title_{index}")).strip() or f"Bölüm {index + 1}"
            upload_files = [file for file in request.files.getlist(f"manifest_{index}") if file and file.filename]
            if not upload_files:
                continue

            section_dir = tmp_dir / f"section_{index + 1}"
            section_dir.mkdir(parents=True, exist_ok=True)
            asset_files = request.files.getlist(f"assets_{index}")
            assets_by_name = save_uploaded_assets(asset_files, section_dir)
            manifests = []

            for manifest_index, upload_file in enumerate(upload_files):
                manifest_dir = section_dir / f"manifest_{manifest_index + 1}"
                manifest_dir.mkdir(parents=True, exist_ok=True)

                try:
                    data, base_dir = load_uploaded_manifest(upload_file, manifest_dir)
                except Exception as exc:
                    return render_template("index.html", error=str(exc)), 400

                copy_assets_to_required_paths(data, section_dir, assets_by_name)
                manifests.append({"data": data, "base_dir": section_dir})

            sections.append(
                {
                    "title": section_title,
                    "manifests": manifests,
                }
            )

        if not sections:
            return render_template("index.html", error="Geçerli bir manifest dosyası yüklenmedi."), 400

        output_path = OUTPUT_DIR / f"{slugify(exam_title)}.pdf"
        create_pdf_from_sections(sections, output_path, exam_title)

    return send_file(output_path, as_attachment=True, download_name=output_path.name, mimetype="application/pdf")


if __name__ == "__main__":
    app.run(debug=True, port=5050)
