import os
from base64 import b64decode
from binascii import Error
import sqlite3
from contextlib import closing
from html import escape
from hmac import compare_digest
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("VISITAS_DB", ROOT / "visitas.sqlite3"))
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/foto.png": ("foto.png", "image/png"),
    "/O_Vento_no_Rosto.mp3": ("O_Vento_no_Rosto.mp3", "audio/mpeg"),
}


def respond(start_response, status, body=b"", content_type="text/plain; charset=utf-8", headers=()):
    start_response(status, [("Content-Type", content_type), ("Content-Length", str(len(body))), *headers])
    return [body]


def visit_page(start_response, status="200 OK", message=""):
    template = (ROOT / "visitas.html").read_text(encoding="utf-8")
    feedback = f'<p role="status">{message}</p>' if message else ""
    body = template.replace("<!-- feedback -->", feedback).encode("utf-8")
    return respond(start_response, status, body, "text/html; charset=utf-8")


def inbox(environ, start_response):
    password = os.environ.get("VISITAS_SENHA")
    headers = [("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex")]
    if not password:
        return respond(start_response, "503 Service Unavailable", b"Consulta indisponivel.", headers=headers)
    scheme, _, token = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
    try:
        credentials = b64decode(token, validate=True) if scheme.lower() == "basic" else b""
    except (Error, ValueError):
        credentials = b""
    if not compare_digest(credentials, f"felipe:{password}".encode("utf-8")):
        headers.append(("WWW-Authenticate", 'Basic realm="Recados do Felipe", charset="UTF-8"'))
        return respond(start_response, "401 Unauthorized", b"Entre para consultar os recados.", headers=headers)

    visits = []
    if DATABASE.is_file():
        with closing(sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True)) as database:
            visits = database.execute(
                "SELECT nome, assunto, mensagem, criado_em FROM visitas ORDER BY id DESC"
            ).fetchall()
    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(value or '')}</td>" for value in visit) + "</tr>"
        for visit in visits
    )
    content = (
        "<table><thead><tr><th>Nome</th><th>Assunto</th><th>Mensagem</th><th>Data (UTC)</th></tr>"
        f"</thead><tbody>{rows}</tbody></table>"
        if visits else "<p>Nenhum recado recebido.</p>"
    )
    body = (
        '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Recados do Felipe</title>'
        '<style>body{font:1rem system-ui;margin:2rem auto;padding:0 1rem;max-width:60rem}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}'
        'td,th{padding:.6rem;text-align:left;border-bottom:1px solid #ccc}</style>'
        '<main><h1>Recados recebidos</h1>'
        f'{content}<p><a href="/visitas">Voltar ao formulário</a></p></main></html>'
    ).encode("utf-8")
    return respond(start_response, "200 OK", body, "text/html; charset=utf-8", headers)


def application(environ, start_response):
    path = environ["PATH_INFO"]
    method = environ["REQUEST_METHOD"]
    if method == "GET" and path in ASSETS:
        filename, mime_type = ASSETS[path]
        return respond(start_response, "200 OK", (ROOT / filename).read_bytes(), mime_type)
    if method == "GET" and path == "/visitas/recados":
        return inbox(environ, start_response)
    if path != "/visitas":
        return respond(start_response, "404 Not Found", b"Pagina inexistente.")
    if method == "GET":
        saved = parse_qs(environ["QUERY_STRING"]).get("salvo") == ["1"]
        return visit_page(start_response, message="Visita registrada com sucesso." if saved else "")
    if method != "POST":
        return respond(start_response, "405 Method Not Allowed", headers=[("Allow", "GET, POST")])

    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        if not 0 < length <= 8192:
            raise ValueError
        fields = parse_qs(environ["wsgi.input"].read(length).decode("utf-8"), max_num_fields=3)
        name, subject, message = (fields.get(key, [""])[0].strip() for key in ("nome", "assunto", "mensagem"))
    except ValueError:
        return visit_page(start_response, "400 Bad Request", "Envio inválido.")
    if not (0 < len(name) <= 60 and subject in {"Programação", "Portfólio", "Outro"} and 0 < len(message) <= 280):
        return visit_page(start_response, "400 Bad Request", "Preencha todos os campos com valores válidos.")

    with closing(sqlite3.connect(DATABASE)) as database, database:
        database.execute(
            """CREATE TABLE IF NOT EXISTS visitas (
                id INTEGER PRIMARY KEY, nome TEXT NOT NULL, assunto TEXT NOT NULL,
                mensagem TEXT NOT NULL, criado_em TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        database.execute("INSERT INTO visitas (nome, assunto, mensagem) VALUES (?, ?, ?)", (name, subject, message))
    return respond(start_response, "303 See Other", headers=[("Location", "/visitas?salvo=1")])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    with make_server("0.0.0.0", port, application) as server:
        print(f"Portfólio em http://localhost:{port}", flush=True)
        server.serve_forever()
