"""
Ayudantes para leer el portal de Compras Dominicanas (SECP) con Playwright.

Por que existe este archivo:
  El 30-nov-2026 el boton "Descargar Pliego" empezo a fallar aunque el portal
  estaba disponible. Los registros mostraron que la busqueda funcionaba y la
  licitacion aparecia, pero ninguno de los 7 selectores encontraba el boton
  "Detalle". Dos causas posibles, ambas cubiertas aqui:
    1. El portal responde en ingles al navegador del servidor (el navegador
       de Playwright se presenta como en-US por defecto), asi que los textos
       "Detalle", "Buscar", etc. no existen.
    2. La fila encontrada no era la fila de la tabla (el buscador de texto
       generico podia devolver otro elemento, por ejemplo el resumen del filtro).

  Estas funciones no dependen del idioma, buscan la fila de verdad y, si algo
  falla, dejan en los registros de Railway lo que la pagina mostraba.
"""
import os
import re

TEMP_DIR_DEFECTO = "/tmp"

# Textos del portal en espanol e ingles (se comparan sin distinguir mayusculas)
RE_FILTRO = re.compile(r"buscar resultados por|search results (by|for)|results (by|for)|filtered by", re.I)
RE_BORRAR = re.compile(r"^\s*(borrar|limpiar|clear|reset)\b", re.I)


def opciones_contexto():
    """Opciones para browser.new_context(): pedirle al portal la version en espanol."""
    return dict(
        accept_downloads=True,
        locale="es-DO",
        timezone_id="America/Santo_Domingo",
        extra_http_headers={"Accept-Language": "es-DO,es;q=0.9,en;q=0.4"},
    )


def _referencia_segura(referencia):
    """Las referencias son tipo HRLMK-DAF-CM-2026-0055. Se quitan comillas para no romper el XPath."""
    return re.sub(r"[\"'\\]", "", referencia or "").strip()


def encontrar_fila(page, referencia, espera_ms=30000):
    """
    Devuelve (fila, elemento_referencia). 'fila' es la fila <tr> mas interna que contiene
    la referencia y se ve en pantalla; None si no hay ninguna.
    'elemento_referencia' es el elemento que contiene el texto (puede ser None).
    """
    ref = _referencia_segura(referencia)

    # Fila mas interna: contiene la referencia y no contiene otra fila que tambien la contenga.
    # (Si el portal usa tablas dentro de tablas, esto evita quedarse con una fila contenedora.)
    # Se EXCLUYE la fila del titulo del filtro ("Buscar resultados por 'REF' (Filtrando en: ...)"):
    # tambien contiene la referencia, pero no es un resultado y no tiene boton Detalle.
    # Ese fue el error del 30-nov: se elegia esa fila y el boton Detalle nunca aparecia.
    xpath_fila = (
        f'//tr[contains(normalize-space(.), "{ref}") '
        f'and not(.//tr[contains(normalize-space(.), "{ref}")]) '
        f'and not(.//*[contains(@class, "GridTitle") or contains(@class, "FilteringOver")])]'
    )
    fila_loc = page.locator(f"xpath={xpath_fila}")

    # La tabla se llena por AJAX; se espera a que aparezca alguna fila visible
    try:
        fila_loc.first.wait_for(state="visible", timeout=espera_ms)
    except Exception:
        pass

    try:
        total = fila_loc.count()
    except Exception:
        total = 0

    for i in range(min(total, 10)):
        candidata = fila_loc.nth(i)
        try:
            if candidata.is_visible():
                try:
                    elemento = candidata.locator(
                        f'xpath=.//*[contains(normalize-space(text()), "{ref}")]'
                    ).first
                    if elemento.count() == 0:
                        elemento = None
                except Exception:
                    elemento = None
                return candidata, elemento
        except Exception:
            continue

    return None, None


def repetir_busqueda(page, log=print):
    """
    Vuelve a lanzar la busqueda con lo que ya esta escrito en el cuadro.
    El buscador del portal a veces tarda mas de 30 s o no responde; repetirla suele bastar.
    """
    try:
        boton = page.locator(
            'input[type="button"][value="Buscar"], input[type="button"][value="Search"]'
        ).first
        if boton.is_visible(timeout=3000):
            boton.click()
            log("   Busqueda repetida con el boton Buscar")
            return True
    except Exception:
        pass
    try:
        page.locator("#txtAllWords2Search").press("Enter")
        log("   Busqueda repetida con Enter")
        return True
    except Exception:
        return False


def _primer_visible(localizador, maximo=8):
    """De varios elementos que coinciden, el primero que se ve; si ninguno se ve, None."""
    try:
        total = localizador.count()
    except Exception:
        return None
    for i in range(min(total, maximo)):
        try:
            candidato = localizador.nth(i)
            if candidato.is_visible():
                return candidato
        except Exception:
            continue
    return None


# Selectores del boton "Detalle", del mas especifico al mas general.
# Los de id/href/onclick no dependen del idioma; los de texto cubren espanol e ingles.
SELECTORES_DETALLE = [
    '[id*="lnkDetailLink"]',
    'input[value*="etalle" i]',
    'input[value*="detail" i]',
    'button:text-matches("^\\\\s*(Detalle|Detail|Details)\\\\s*$", "i")',
    'a[title="Detalle"]',
    'a[title="Detail"]',
    'a[title="Details"]',
    'a[title*="etalle" i]',
    'a[title*="detail" i]',
    'a[id*="detail" i]',
    'a[id*="detalle" i]',
    'a[href*="Detail" i]',
    'a[onclick*="Detail" i]',
    'a:text-matches("^\\\\s*(Detalle|Detail|Details|Ver detalle|View detail)\\\\s*$", "i")',
    'input[type="image"][title*="etalle" i]',
    'input[type="image"][title*="detail" i]',
    'img[title*="etalle" i]',
    'img[title*="detail" i]',
    'img[alt*="etalle" i]',
    'img[alt*="detail" i]',
    'a[href="javascript:void(0)"]',
]


def encontrar_boton_detalle(fila, elemento_referencia=None, log=print):
    """
    Busca el control que abre el detalle de la licitacion dentro de la fila.
    Devuelve el localizador o None. Como ultimo recurso devuelve el enlace de la
    propia referencia (en muchos portales, clicar la referencia abre el detalle).
    """
    for i, selector in enumerate(SELECTORES_DETALLE):
        try:
            boton = _primer_visible(fila.locator(selector))
            if boton is not None:
                log(f"   Boton Detalle encontrado con selector {i+1}: {selector}")
                return boton
        except Exception as e:
            log(f"   Selector {i+1} dio error: {str(e)[:60]}")

    # Ultimo recurso 1: la referencia misma es un enlace
    if elemento_referencia is not None:
        try:
            enlace = _primer_visible(elemento_referencia.locator("xpath=ancestor-or-self::a"))
            if enlace is not None:
                log("   Usando el enlace de la propia referencia como boton Detalle")
                return enlace
        except Exception:
            pass

    # Ultimo recurso 2: el unico enlace visible de la fila
    try:
        enlaces = fila.locator("a")
        visibles = []
        for i in range(min(enlaces.count(), 10)):
            if enlaces.nth(i).is_visible():
                visibles.append(enlaces.nth(i))
        if len(visibles) == 1:
            log("   Usando el unico enlace visible de la fila como boton Detalle")
            return visibles[0]
    except Exception:
        pass

    return None


def volcar_diagnostico(page, fila=None, temp_dir=TEMP_DIR_DEFECTO, log=print):
    """
    Deja en los registros lo que el portal estaba mostrando cuando algo fallo,
    para poder arreglarlo sin adivinar. No lanza errores.
    """
    try:
        idioma = page.evaluate("document.documentElement.lang || ''")
    except Exception:
        idioma = "?"
    try:
        log(f"   [diagnostico] url={page.url} titulo={page.title()!r} idioma_pagina={idioma!r}")
    except Exception:
        pass
    try:
        texto = page.locator("body").inner_text(timeout=5000)
        texto = re.sub(r"\s+", " ", texto).strip()
        log(f"   [diagnostico] texto visible (primeros 1500): {texto[:1500]}")
    except Exception as e:
        log(f"   [diagnostico] no se pudo leer el texto: {str(e)[:80]}")
    if fila is not None:
        try:
            html = fila.first.evaluate("e => e.outerHTML")
            html = re.sub(r"\s+", " ", html)
            log(f"   [diagnostico] HTML de la fila (primeros 2500): {html[:2500]}")
        except Exception as e:
            log(f"   [diagnostico] no se pudo leer la fila: {str(e)[:80]}")
    # La tabla de resultados (la mas interna que tiene el encabezado "Referencia")
    try:
        tabla = page.evaluate("""() => {
            const ts = [...document.querySelectorAll('table')].filter(
                t => /Referencia|Reference/.test(t.innerText) && !t.querySelector('table'));
            return ts.length ? ts[0].outerHTML : '';
        }""")
        tabla = re.sub(r"\s+", " ", tabla or "")
        log(f"   [diagnostico] tabla de resultados ({len(tabla)} car., primeros 3000): {tabla[:3000]}")
    except Exception as e:
        log(f"   [diagnostico] no se pudo leer la tabla: {str(e)[:80]}")
    try:
        os.makedirs(temp_dir, exist_ok=True)
        page.screenshot(path=os.path.join(temp_dir, "debug_error.png"))
    except Exception:
        pass
