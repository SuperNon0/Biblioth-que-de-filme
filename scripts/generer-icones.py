#!/usr/bin/env python3
"""Génère une fois les icônes d'app de Ciné (écran d'accueil), à la couleur lavande.

Outil de développement (nécessite Pillow : apt install python3-pil) :
    python3 scripts/generer-icones.py
Produit panel/static/icones/ : icone-192.png, icone-512.png, icone-maskable.png
(Android : dessin dans le cercle central de 80 %), apple-touch-icon.png (180×180,
sans transparence) et favicon.svg. Le kit de la Passerelle les sert sans
connexion (/icone-192.png, /icone-512.png, /icone-maskable.png,
/apple-touch-icon.png, /favicon.ico). La couleur de l'interface se choisit dans
l'Apparence commune ; l'icône reste lavande. Les PNG produits sont committés.

Dessin « plein cadre » : le clap occupe toute l'icône (fond = accent), sans
coins arrondis ni marge sur les PNG, car iOS et Android arrondissent
eux-mêmes. Le SVG (onglet du navigateur) garde des coins arrondis.
"""
import os
import sys

# Lavande, l'accent par défaut d'Encre (variante sombre) : accent, haut (plus clair), encre.
ACCENTS = {
    "lavande": ("#a99bff", "#c4baff", "#120d2e"),
}
TAILLES = (180, 192, 512)


def svg(accent, haut, encre):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{haut}"/><stop offset="1" stop-color="{accent}"/>
  </linearGradient><clipPath id="c"><rect width="100" height="100" rx="22"/></clipPath></defs>
  <g clip-path="url(#c)">
  <rect width="100" height="100" fill="url(#g)"/>
  <path d="M0 33 L100 15 L100 37 L0 55 Z" fill="{encre}" opacity=".94"/>
  <g fill="{accent}">
    <path d="M9 32.6 l11 -2 l-6.5 16.5 l-11 2 Z"/>
    <path d="M33 28.3 l11 -2 l-6.5 16.5 l-11 2 Z"/>
    <path d="M57 24 l11 -2 l-6.5 16.5 l-11 2 Z"/>
    <path d="M81 19.7 l11 -2 l-6.5 16.5 l-11 2 Z"/>
  </g>
  <path d="M38 61 L69 77 L38 93 Z" fill="{encre}"/>
  </g>
</svg>"""


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def dessiner(accent, haut, encre, taille):
    """Même dessin que svg(), tracé avec Pillow (suréchantillonné 4×)."""
    from PIL import Image, ImageDraw
    n = taille * 4
    k = n / 100
    a, h, e = _hex(accent), _hex(haut), _hex(encre)
    img = Image.new("RGB", (n, n))
    d = ImageDraw.Draw(img)
    for y in range(n):  # dégradé vertical haut → accent
        t = y / (n - 1)
        d.line([(0, y), (n, y)], fill=tuple(round(h[i] + (a[i] - h[i]) * t) for i in range(3)))
    # bande du clap (opacité .94 sur le dégradé : quasi l'encre)
    bande = Image.new("L", (n, n), 0)
    ImageDraw.Draw(bande).polygon([(0, 33 * k), (n, 15 * k), (n, 37 * k), (0, 55 * k)], fill=240)
    img.paste(Image.new("RGB", (n, n), e), (0, 0), bande)
    d = ImageDraw.Draw(img)
    for x0, y0 in ((9, 32.6), (33, 28.3), (57, 24), (81, 19.7)):
        pts = [(x0, y0), (x0 + 11, y0 - 2), (x0 + 4.5, y0 + 14.5), (x0 - 6.5, y0 + 16.5)]
        d.polygon([(x * k, y * k) for x, y in pts], fill=a)
    d.polygon([(38 * k, 61 * k), (69 * k, 77 * k), (38 * k, 93 * k)], fill=e)
    return img.resize((taille, taille), Image.LANCZOS)


def maskable(accent, haut, encre, taille=512, part=0.62):
    """Icône « maskable » : fond plein à l'accent, dessin réduit au centre.

    Android découpe l'icône (cercle, goutte…) : tout le dessin doit tenir dans
    le cercle central de 80 %. Le dessin, à coins arrondis, occupe ``part`` du
    côté : son coin le plus éloigné reste à 38 % du centre (< 40 %)."""
    from PIL import Image, ImageDraw
    fond = Image.new("RGB", (taille, taille))
    a, h = _hex(accent), _hex(haut)
    d = ImageDraw.Draw(fond)
    for y in range(taille):  # même dégradé que le dessin, sans le clap
        t = y / (taille - 1)
        d.line([(0, y), (taille, y)], fill=tuple(round(h[i] + (a[i] - h[i]) * t) for i in range(3)))
    cote = round(taille * part)
    dessin = dessiner(accent, haut, encre, cote)
    masque = Image.new("L", (cote * 4, cote * 4), 0)
    ImageDraw.Draw(masque).rounded_rectangle([0, 0, cote * 4 - 1, cote * 4 - 1], radius=round(cote * 4 * 0.22), fill=255)
    masque = masque.resize((cote, cote), Image.LANCZOS)
    pos = (taille - cote) // 2
    fond.paste(dessin, (pos, pos), masque)
    return fond


def main():
    """Les icônes de Ciné servies par le kit (lavande, l'accent par défaut)."""
    dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "panel", "static", "icones")
    os.makedirs(dossier, exist_ok=True)
    acc, haut, encre = ACCENTS["lavande"]
    with open(os.path.join(dossier, "favicon.svg"), "w", encoding="utf-8") as fh:
        fh.write(svg(acc, haut, encre) + "\n")
    dessiner(acc, haut, encre, 192).save(os.path.join(dossier, "icone-192.png"), optimize=True)
    dessiner(acc, haut, encre, 512).save(os.path.join(dossier, "icone-512.png"), optimize=True)
    # iPhone : 180×180, PNG plein, sans transparence (RGB).
    dessiner(acc, haut, encre, 180).save(os.path.join(dossier, "apple-touch-icon.png"), optimize=True)
    # Android : dessin dans le cercle central (marge de sécurité).
    maskable(acc, haut, encre).save(os.path.join(dossier, "icone-maskable.png"), optimize=True)
    print("Icônes générées dans", os.path.normpath(dossier))


if __name__ == "__main__":
    sys.exit(main())
