"""Produce a self-contained, offline preview and portable ZIP downloads."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from zipfile import ZipFile

from study_agent_plugins.workbench import ROOT, _read, courses, release


def build_showcase(destination: Path) -> None:
    products = []
    for key in courses():
        bundle = release(key, portable=True)
        with ZipFile(io.BytesIO(bundle.package)) as archive:
            css, html, js = (
                archive.read("page." + ext).decode("utf-8")
                for ext in ("css", "html", "js")
            )
        # Content comes only from bundled assets. The frame has no parent bridge or network.
        page = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "form-action 'none'; base-uri 'none'\">"
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<style>*{box-sizing:border-box}button,input,select{min-height:44px}"
            + css
            + "</style></head><body>"
            + html
            + "<script>"
            + js
            + "</script></body></html>"
        )
        products.append(
            {
                **bundle.info,
                "name": courses()[key]["name"],
                "page": page,
                "zip": base64.b64encode(bundle.package).decode("ascii"),
            }
        )
    payload = json.dumps(products, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    template = _read(ROOT.joinpath("showcase.html"))
    if template.count("__MEDICAL_CATALOG__") != 1:
        raise ValueError("试用页目录占位符丢失")
    document = template.replace("__MEDICAL_CATALOG__", payload, 1)
    destination.write_text(document, encoding="utf-8")
