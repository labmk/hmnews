"""The string tables stay honest (hmkit blocks/i18n.md): every language has every key, invents
none, keeps the placeholders and names itself; every key the code asks for exists; the page
follows Accept-Language and says it varies."""
import json
import re

from conftest import ROOT, auth

DIR = ROOT / "hmnews" / "i18n"
FILES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in DIR.glob("*.json")}
EN = FILES["en"]["strings"]
FIELD = re.compile(r"\{(\w+)\}")


def test_no_gaps_no_orphans_same_placeholders_and_each_file_names_itself():
    assert set(FILES) == {"en", "de", "ru"}
    for code, data in FILES.items():
        assert data["_meta"]["code"] == code and data["_meta"]["label"].strip()
        s = data["strings"]
        assert set(s) == set(EN), (code, set(EN) ^ set(s))
        for k, v in s.items():
            assert v.strip(), (code, k)
            assert set(FIELD.findall(v)) == set(FIELD.findall(EN[k])), (code, k)


def test_every_key_the_code_asks_for_exists():
    src = "".join(p.read_text() for p in (ROOT / "hmnews").glob("*.py"))
    used = {k for k in re.findall(r"""\bt\(\s*["']([a-z_.]+)["']""", src) if not k.endswith(".")}
    assert used and used <= set(EN), used - set(EN)


def test_the_page_follows_accept_language_and_says_it_varies(client):
    for header, lang, word in (("de-DE,de;q=0.9", "de", "Jetzt"), ("ru", "ru", "Сейчас"), ("fr-FR", "en", "Now")):
        r = client.get("/", headers={**auth("anna"), "Accept-Language": header})
        assert f'<html lang="{lang}">' in r.text and word in r.text, lang
        assert "accept-language" in r.headers["vary"].lower()
