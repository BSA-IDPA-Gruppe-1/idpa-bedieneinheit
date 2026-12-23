"""Gemeinsame Handgriffe für die Browser-Tests: bedient die App so, wie man es auf dem jeweiligen Bildschirm tut.
Auf dem Handy liegen seltene Funktionen im Blatt «Mehr», Hilfe und Vollbild im Blatt «Fahrzeugstatus»."""
MEHR=("#fnacht","#fhindernis","#fart","#fstart","#fzurueck","#ferkunden","#fgitter","#fkreuz","#ffokus","#fbogenein","#fradarein","label[for='fgitter']","label[for='fkreuz']","label[for='fbogenein']","label[for='fradarein']")
def handy(pg): return pg.evaluate("HANDY.matches")
def klick(pg,sel):
    """Tippt sel an und öffnet vorher das Blatt oder Menü, in dem es auf diesem Bildschirm steht."""
    if not handy(pg):
        if sel in MEHR[6:] and not pg.locator("#einblmenu").is_visible(): pg.locator("#feinbl").click()
        pg.locator(sel).click(); return
    knopf="#fmehr" if sel in MEHR else "#statusleiste"
    zu="#mehrzu" if sel in MEHR else "#statuszu"
    if not pg.locator(sel).is_visible(): pg.locator(knopf).click(); pg.wait_for_timeout(400)
    pg.locator(sel).click(); pg.wait_for_timeout(60)
    if pg.locator(zu).is_visible() and not pg.locator("#mehrdialog" if zu=="#mehrzu" else "#statusblatt").evaluate("e=>e.hidden"): pg.locator(zu).click()
    pg.wait_for_timeout(250)
def aufklappen(pg):
    """Öffnet im Bereich System alle zugeklappten Karten durch Antippen des Titels."""
    if not handy(pg): return
    for t in pg.locator("#v-einstellungen .klappbar:not(.offen) > .kopf h2").all()[::-1]:
        if t.is_visible(): t.click()
    pg.wait_for_timeout(400)
