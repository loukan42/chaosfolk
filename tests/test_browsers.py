"""Several browsers: Chromium, Firefox and WebKit.

Covers each user's browser (sheet, draw, session), the scenario that keeps its browser, the replay and the export
that follow it, and the `chaosfolk browsers` pass that compares a journey from one browser to the next.

The cases without a browser run in CI, which does not install Playwright. The cases "in the three browsers" open
a real trapped page (button hidden in WebKit, overflow in Firefox) and are skipped when Playwright, Firefox or
WebKit is missing: `chaosfolk install-browser chromium firefox webkit`.
"""
import asyncio
import contextlib
import io
import json
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from chaosfolk import browsers, cli, draw, engine, regression


def faux_navigateur(moteur, version='1.0'):
    return SimpleNamespace(browser_type=SimpleNamespace(name=moteur), version=version, close=AsyncMock())


class DeviceSettingsPerEngine(unittest.TestCase):
    def test_firefox_n_a_pas_is_mobile_mais_garde_le_toucher(self):
        options = engine.options_appareil('mobile', 'firefox')
        self.assertNotIn('is_mobile', options)
        self.assertTrue(options['has_touch'])
        self.assertEqual(options['viewport'], {'width': 390, 'height': 844})
        self.assertIn('Firefox/', options['user_agent'])

    def test_webkit_a_un_agent_d_iphone_et_chromium_reste_inchange(self):
        self.assertIn('iPhone', engine.options_appareil('mobile', 'webkit')['user_agent'])
        self.assertTrue(engine.options_appareil('tablet', 'webkit')['is_mobile'])
        self.assertEqual(engine.options_appareil('mobile', 'chromium'), engine.APPAREILS['mobile'])
        self.assertEqual(engine.options_appareil('desktop', 'firefox'), engine.APPAREILS['desktop'])

    def test_les_reglages_communs_ne_sont_pas_modifies(self):
        engine.options_appareil('mobile', 'firefox')['viewport']['width'] = 1
        self.assertTrue(engine.APPAREILS['mobile']['is_mobile'])
        self.assertEqual(engine.APPAREILS['mobile']['viewport']['width'], 390)

    def test_noms_de_navigateur(self):
        for valeur, attendu in (('Firefox', 'firefox'), ('webkit', 'webkit'), ('chrome', 'chromium'),
                                ('msedge', 'chromium'), (' chromium ', 'chromium')):
            self.assertEqual(engine.nom_navigateur(valeur), attendu)
        for valeur in ('safari', '', None, 'opera'):
            with self.assertRaises(ValueError):
                engine.nom_navigateur(valeur)

    def test_moteur_d_un_navigateur_lance(self):
        self.assertEqual(engine.moteur_de(faux_navigateur('webkit')), 'webkit')
        self.assertEqual(engine.moteur_de(MagicMock()), 'chromium')

    def test_canal_du_rejeu(self):
        self.assertEqual(engine.canal_rejeu('webkit', {'navigateur': 'firefox'}), 'webkit')
        self.assertEqual(engine.canal_rejeu(None, {'navigateur': 'firefox'}), 'firefox')
        # Chromium garde le repli habituel sur Edge puis Chrome ; un ancien scénario n'a pas de navigateur
        self.assertIsNone(engine.canal_rejeu(None, {'navigateur': 'chromium'}))
        self.assertIsNone(engine.canal_rejeu(None, {}))
        self.assertIsNone(engine.canal_rejeu(None, {'navigateur': 'inconnu'}))


class SessionWithSeveralBrowsers(unittest.TestCase):
    def test_un_moteur_est_lance_une_fois_a_la_premiere_demande(self):
        engine.charger_moteur()
        principal = faux_navigateur('chromium')
        seance = SimpleNamespace(navigateur=principal, navigateurs={'chromium': principal},
                                 verrou_navigateurs=asyncio.Lock(), pw=object(),
                                 opts=SimpleNamespace(visible=False), journal=MagicMock())
        lances = []

        async def lancer(pw, visible=False, canal=None):
            lances.append(canal)
            return faux_navigateur(canal, '140'), canal

        async def scenario():
            pour = partial(engine.Horde.navigateur_pour, seance)
            return [await pour(None), await pour('chromium'), await pour('Firefox'), await pour('firefox')]

        with patch.object(engine, 'lancer_navigateur', lancer):
            obtenus = asyncio.run(scenario())
        self.assertIs(obtenus[0], principal)
        self.assertIs(obtenus[1], principal)
        self.assertIs(obtenus[2], obtenus[3])
        self.assertEqual(lances, ['firefox'])
        seance.journal.assert_called_once_with({'type': 'navigateur', 'navigateur': 'firefox', 'version': '140'})

    def test_un_navigateur_inconnu_dans_une_fiche_est_refuse(self):
        seance = SimpleNamespace(navigateur=None, navigateurs={})
        with self.assertRaises(ValueError):
            asyncio.run(engine.Horde.navigateur_pour(seance, 'netscape'))


class DrawSpreadAcrossBrowsers(unittest.TestCase):
    def tirer(self, **options):
        return draw.tirer_horde('ux', 6, ['Create a quote'], 42, {'nom': 'Demo', 'url': ''}, **options)

    def test_repartition_egale_et_reproductible(self):
        personas, tirage = self.tirer()
        draw.repartir_navigateurs(personas, tirage, ['chromium', 'firefox', 'webkit'], 42)
        choix = [h['navigateur'] for h in personas['humains']]
        self.assertEqual(sorted(choix), ['chromium'] * 2 + ['firefox'] * 2 + ['webkit'] * 2)
        autres, autre_tirage = self.tirer()
        draw.repartir_navigateurs(autres, autre_tirage, ['chromium', 'firefox', 'webkit'], 42)
        self.assertEqual([h['navigateur'] for h in autres['humains']], choix)
        self.assertEqual(tirage['navigateurs'], {h['id']: h['navigateur'] for h in personas['humains']})

    def test_la_repartition_ne_change_pas_le_reste_du_tirage(self):
        sans, _ = self.tirer()
        avec, tirage = self.tirer()
        draw.repartir_navigateurs(avec, tirage, ['firefox', 'webkit'], 42)
        for a, b in zip(sans['humains'], avec['humains']):
            self.assertEqual(a, {k: v for k, v in b.items() if k != 'navigateur'})

    def test_la_fiche_de_l_humain_nomme_son_navigateur(self):
        self.assertEqual(engine.navigateur_fiche('webkit'), ', browser WebKit (the engine of Safari)')
        self.assertEqual(engine.navigateur_fiche(None), '')


class ScenarioKeepsItsBrowser(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.base = Path(dossier.name)
        (self.base / 'config.json').write_text(json.dumps({'url': 'http://127.0.0.1:5180/', 'navigateur': 'chromium'}))

    def journal(self, *evenements):
        (self.base / 'journal.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in evenements), encoding='utf-8')

    @staticmethod
    def action(h, n):
        return {'type': 'action', 'h': h, 'n': n, 't': n, 'action': 'click', 'resultat': 'ok', 'change': True,
                'cible': {'role': 'button', 'nom': 'Next'}, 'url': 'http://127.0.0.1:5180/'}

    def test_le_navigateur_du_journal(self):
        self.journal({'type': 'arrivee', 'h': 'h01', 'url': 'http://127.0.0.1:5180/', 'navigateur': 'firefox'},
                     self.action('h01', 1))
        sc = engine.extraire(self.base, 'h01')
        self.assertEqual(sc['navigateur'], 'firefox')
        self.assertEqual(len(sc['etapes']), 1)

    def test_a_defaut_la_fiche_puis_la_seance(self):
        self.journal({'type': 'arrivee', 'h': 'h01', 'url': 'http://127.0.0.1:5180/'}, self.action('h01', 1))
        self.assertEqual(engine.extraire(self.base, 'h01')['navigateur'], 'chromium')
        (self.base / 'personas.json').write_text(json.dumps({'humains': [{'id': 'h01', 'navigateur': 'webkit'}]}))
        self.assertEqual(engine.extraire(self.base, 'h01')['navigateur'], 'webkit')

    def test_un_scenario_coordonne_reste_dans_un_seul_navigateur(self):
        self.journal({'type': 'arrivee', 'h': 'h01', 'url': 'http://127.0.0.1:5180/', 'navigateur': 'firefox'},
                     {'type': 'arrivee', 'h': 'h02', 'url': 'http://127.0.0.1:5180/', 'navigateur': 'webkit'},
                     self.action('h01', 1), self.action('h02', 1))
        with self.assertRaisesRegex(ValueError, 'navigateurs différents'):
            engine.extraire_plusieurs(self.base, ['h01', 'h02'])

    def test_l_export_suit_le_navigateur_du_scenario(self):
        sc = {'url': 'http://127.0.0.1:5180/', 'appareil': 'mobile', 'navigateur': 'firefox',
              'etapes': [{'action': 'click', 'args': {}, 'cible': {'role': 'button', 'nom': 'Next'}}],
              'attendu': [{'type': 'text-visible', 'texte': 'Quote ready'}], 'pannes': []}
        donnees = regression.portable_scenario(sc)
        self.assertEqual(donnees['browser'], 'firefox')
        self.assertNotIn('is_mobile', donnees['contexts']['firefox'])
        self.assertTrue(donnees['contexts']['webkit']['is_mobile'])
        self.assertIn('SCENARIO["contexts"][engine]', regression.RUNTIME)
        self.assertIn('os.environ.get("CHAOSFOLK_BROWSER", SCENARIO["browser"])', regression.RUNTIME)


class BrowserComparison(unittest.TestCase):
    @staticmethod
    def cellule(verdict='holds', etapes=None, erreurs=(), **reste):
        return {'verdict': verdict, 'etapes': etapes or [], 'erreurs_page': list(erreurs), 'raisons': [], **reste}

    @staticmethod
    def etape(n, ok=True, debordement=False, message=''):
        return {'etape': n, 'action': 'click', 'ok': ok, 'message': message, 'capture': None,
                'debordement': debordement, 'hors_cadre': ['div.large'] if debordement else []}

    def test_verdicts(self):
        self.assertEqual(browsers.verdict([{'ok': True}] * 3, 3), 'holds')
        self.assertEqual(browsers.verdict([{'ok': False}] * 3, 3), 'breaks')
        self.assertEqual(browsers.verdict([{'ok': False}, {'ok': True}, {'ok': True}], 3), 'flaky')
        self.assertEqual(browsers.verdict([{'ok': True}, {'ok': None}], 2), 'rerun')
        self.assertEqual(browsers.verdict([{'ok': None}], 1), 'no-replay')

    def test_aucun_ecart_quand_tout_est_pareil(self):
        cellules = {m: self.cellule(etapes=[self.etape(1)]) for m in ('chromium', 'firefox', 'webkit')}
        self.assertEqual(browsers.ecarts(cellules, 'chromium'), [])

    def test_ecarts_de_verdict_d_erreur_et_de_mise_en_page(self):
        cellules = {
            'chromium': self.cellule(etapes=[self.etape(1), self.etape(2)], erreurs=['commune']),
            'firefox': self.cellule(etapes=[self.etape(1), self.etape(2, debordement=True)],
                                    erreurs=['commune', 'TypeError: x is undefined']),
            'webkit': self.cellule('no-replay', etapes=[self.etape(1), self.etape(2, ok=False, message='not found')],
                                   rejeu_impossible='the replay left the journey at step 2'),
        }
        trouves = browsers.ecarts(cellules, 'chromium')
        genres = {(e['navigateur'], e['genre'], e['etape']) for e in trouves}
        self.assertEqual(genres, {('firefox', 'layout', 2), ('firefox', 'javascript-error', None),
                                  ('webkit', 'verdict', 2)})
        webkit = next(e for e in trouves if e['navigateur'] == 'webkit')
        self.assertIn('chromium: holds; webkit: no-replay', webkit['detail'])

    def test_un_navigateur_absent_n_est_pas_un_ecart(self):
        cellules = {'chromium': self.cellule(), 'webkit': {'verdict': 'absent', 'etapes': [],
                                                          'erreurs_page': [], 'raisons': []}}
        self.assertEqual(browsers.ecarts(cellules, 'chromium'), [])

    def test_le_rapport_recoit_des_chemins_d_images_sous_le_dossier(self):
        with tempfile.TemporaryDirectory() as nom:
            base = Path(nom)
            (base / 'browsers').mkdir()
            (base / 'browsers' / 'browsers.json').write_text(json.dumps({
                'reference': 'chromium', 'navigateurs': {'chromium': {'disponible': True, 'version': '1'}},
                'lignes': [{'nom': 'p01', 'appareil': 'desktop', 'etapes': ['click Suivant'], 'ecarts': [],
                            'cellules': {'chromium': {'verdict': 'holds', 'capture_depart': 'p01/desktop-chromium/essai1-e00.jpg',
                                                      'capture_finale': None,
                                                      'etapes': [{'etape': 1, 'capture': 'p01/desktop-chromium/essai1-e01.jpg'}]}}}]}))
            passe = engine.navigateurs_rapport(base)
            cellule = passe['lignes'][0]['cellules']['chromium']
            self.assertEqual(cellule['capture_depart'], 'browsers/p01/desktop-chromium/essai1-e00.jpg')
            self.assertEqual(cellule['etapes'][0]['capture'], 'browsers/p01/desktop-chromium/essai1-e01.jpg')
            self.assertIsNone(cellule['capture_finale'])
            (base / 'journal.jsonl').write_text('', encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                engine.rapport(base)
            html = (base / 'rapport.html').read_text(encoding='utf-8')
            self.assertIn('browsers/p01/desktop-chromium/essai1-e01.jpg', html)
            self.assertIn('id="browsers-section"', html)
            self.assertIsNone(engine.navigateurs_rapport(base / 'ailleurs'))

    def test_options_refusees(self):
        with self.assertRaisesRegex(ValueError, 'unknown browser: opera'):
            browsers.liste('chromium,opera', engine.MOTEURS, 'browser', str.lower)
        self.assertEqual(browsers.liste('firefox, firefox,webkit', engine.MOTEURS, 'browser', str.lower),
                         ['firefox', 'webkit'])
        self.assertEqual(browsers.nom_de_dossier('quote assistant/step'), 'quote-assistant-step')


class BrowserInstallation(unittest.TestCase):
    def lancer(self, *args):
        with patch('subprocess.call', return_value=0) as appel, contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(['install-browser', *args])
        return code, (appel.call_args.args[0][2:] if appel.called else None)

    def test_chromium_par_defaut(self):
        self.assertEqual(self.lancer(), (0, ['-m', 'playwright', 'install', 'chromium']))

    def test_firefox_et_webkit_sur_demande(self):
        self.assertEqual(self.lancer('firefox', 'webkit', '--with-deps'),
                         (0, ['-m', 'playwright', 'install', 'firefox', 'webkit', '--with-deps']))

    def test_un_nom_inconnu_est_refuse(self):
        self.assertEqual(self.lancer('opera'), (2, None))


def navigateurs_disponibles():
    """Les trois moteurs lancent-ils ici ? Sinon les cas réels sont sautés."""
    try:
        from playwright.async_api import async_playwright  # noqa: F401
    except ImportError:
        return False
    engine.charger_moteur()

    async def essayer():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            for moteur in engine.MOTEURS:
                navigateur = await getattr(pw, moteur).launch()
                await navigateur.close()
    try:
        asyncio.run(essayer())
        return True
    except Exception:
        return False


# Une page piégée : le bouton est caché sous WebKit, la page déborde sous Firefox après le clic.
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Quote</title></head><body>
<h1>Auto quote</h1>
<label for="nom">Name</label> <input id="nom">
<button id="suivant">Next</button>
<p id="resultat"></p>
<script>
const ua = navigator.userAgent;
const firefox = /Firefox\\//.test(ua), webkit = /AppleWebKit/.test(ua) && !/Chrome\\//.test(ua);
const bouton = document.getElementById('suivant');
if (webkit) bouton.style.display = 'none';
bouton.addEventListener('click', () => {
  document.getElementById('resultat').textContent = 'Quote ready for ' + document.getElementById('nom').value;
  if (firefox) document.body.insertAdjacentHTML('beforeend', '<div class="tableau" style="width:3000px">large</div>');
});
</script></body></html>"""

DISPONIBLES = navigateurs_disponibles()


@unittest.skipUnless(DISPONIBLES, 'Playwright, Firefox ou WebKit absent (chaosfolk install-browser chromium firefox webkit)')
class PassInThreeBrowsers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = tempfile.TemporaryDirectory()
        Path(cls.site.name, 'index.html').write_text(PAGE, encoding='utf-8')
        gestionnaire = partial(SimpleHTTPRequestHandler, directory=cls.site.name)
        gestionnaire.log_message = lambda *a: None
        cls.serveur = ThreadingHTTPServer(('127.0.0.1', 0), gestionnaire)
        cls.url = f'http://127.0.0.1:{cls.serveur.server_address[1]}/'
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()
        cls.site.cleanup()

    def test_la_passe_trouve_les_ecarts_de_chaque_navigateur(self):
        with tempfile.TemporaryDirectory() as nom:
            seance = Path(nom) / 'session'
            (seance / 'scenarios').mkdir(parents=True)
            scenario = seance / 'scenarios' / 'p01.json'
            scenario.write_text(json.dumps({
                'url': self.url, 'appareil': 'desktop',
                'etapes': [{'action': 'type', 'args': {'texte': 'Smith'}, 'cible': {'role': 'textbox', 'nom': 'Name'}},
                           {'action': 'click', 'args': {}, 'cible': {'role': 'button', 'nom': 'Next'}}],
                'attendu': [{'type': 'text-visible', 'texte': 'Quote ready for Smith'}]}), encoding='utf-8')
            sortie = io.StringIO()
            with contextlib.redirect_stdout(sortie):
                code = cli.main(['browsers', str(scenario), '--devices', 'desktop,mobile'])
            self.assertEqual(code, 1, sortie.getvalue())
            passe = json.loads((seance / 'browsers' / 'browsers.json').read_text(encoding='utf-8'))
            self.assertEqual(passe['reference'], 'chromium')
            self.assertEqual([l['appareil'] for l in passe['lignes']], ['desktop', 'mobile'])
            for ligne in passe['lignes']:
                with self.subTest(appareil=ligne['appareil']):
                    cellules = ligne['cellules']
                    self.assertEqual(cellules['chromium']['verdict'], 'holds')
                    # Firefox sur téléphone : le contexte s'ouvre sans is_mobile et le parcours tient
                    self.assertEqual(cellules['firefox']['verdict'], 'holds')
                    self.assertEqual(cellules['webkit']['verdict'], 'no-replay')
                    genres = {(e['navigateur'], e['genre'], e['etape']) for e in ligne['ecarts']}
                    self.assertIn(('firefox', 'layout', 2), genres)
                    self.assertIn(('webkit', 'verdict', 2), genres)
                    for moteur in engine.MOTEURS:
                        cellule = cellules[moteur]
                        images = [cellule['capture_depart']] + [e['capture'] for e in cellule['etapes']]
                        self.assertEqual(len(images), 3)
                        for image in images:
                            self.assertTrue((seance / 'browsers' / image).is_file(), image)
            # le rapport montre la section et ses captures, sans erreur JavaScript
            (seance / 'journal.jsonl').write_text('', encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                engine.rapport(seance)
            self.verifier_rapport(seance / 'rapport.html')

    def verifier_rapport(self, rapport):
        async def ouvrir():
            from playwright.async_api import async_playwright
            async with async_playwright() as pw:
                navigateur = await pw.chromium.launch()
                page = await navigateur.new_page()
                erreurs = []
                page.on('pageerror', lambda e: erreurs.append(str(e)))
                await page.goto(rapport.as_uri())
                await page.wait_for_selector('#browsers-section:not([hidden])')
                lignes = await page.locator('#browsers-list table tr').count()
                ecarts = await page.locator('#browsers-list .browser-gap').count()
                images = await page.eval_on_selector_all(
                    '#browsers-list .browser-gap img', 'els => els.map(e => e.complete && e.naturalWidth > 0)')
                await navigateur.close()
                return erreurs, lignes, ecarts, images
        erreurs, lignes, ecarts, images = asyncio.run(ouvrir())
        self.assertEqual(erreurs, [])
        self.assertEqual(lignes, 3)        # en-tête, bureau, téléphone
        self.assertGreaterEqual(ecarts, 4)  # Firefox et WebKit, sur chaque appareil
        self.assertTrue(images and all(images), images)


if __name__ == '__main__':
    unittest.main()
