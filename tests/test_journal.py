"""Test local logging with a disposable state directory."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from elan_dl import journal
from .test_browser_host import request

PAGE = dict(type="page", page="0123456789abcdef" * 2, mode="actif", ttfb_ms=90, fcp_ms=200,
            charge_ms=810, ressources=15, octets_visibles=985230, tailles_nulles=4,
            prechargements=1, exclusions={"taille": 8, "hors_origine": 4})
IMAGE = dict(type="image", page=PAGE["page"], issue="assemble", duree_ms=820, requetes=1,
             octets_attendus=1520000, octets_initiaux=820000, octets_lus=760000,
             octets_inseres=700000)
PAGE_V2 = dict(PAGE, images_externes=4, preconnexions=2, retrouves=1, onglet_masque=0,
               dns_ms=0, connexion_ms=23, attente_ms=62, exclusions={"partage": 3},
               octets_retenus=100000, hors_budget=2, octets_hors_budget=1900000, supplement_768=1)
IMAGE_V2 = dict(IMAGE, externe=1, temporisation=1, sonde_octets=65536)
ELAN = Path(__file__).parents[1] / "elan"


class JournalTest(unittest.TestCase):
    @staticmethod
    def demand_page():
        families = {k: dict.fromkeys(journal.FAMILY, 0) for k in journal.FAMILIES}
        families["images"].update(nombre=15, octets=985000, inconnues=4)
        render = dict.fromkeys(journal.RENDER, 0)
        render.update(familles=families, html_octets=230, lcp_ms=620)
        blank = dict(dict.fromkeys(journal.DECISION_COUNTS, 0), exclusions={}, non_lancees={})
        return {**dict.fromkeys(journal.PAGE_V9, 0), **PAGE_V2, "images_examinees": 4,
                "strategie": "priorite", "prechargements": 0, "retrouves": 0, "preconnexions": 0,
                **dict.fromkeys(journal.BUDGET, 0), "images_visibles_ms": 511,
                "motifs_secondaires": {}, "rendu": render, "decisions": dict.fromkeys(journal.DEPENDENCIES, blank),
                "navigation": dict.fromkeys(journal.NAVIGATION, 0),
                "anticipation": dict.fromkeys(journal.PREDICTION, 0),
                "trafic": dict(dict.fromkeys(journal.TRAFFIC, 0), images=15),
                "ordonnancement": dict(rafales=1, examinees=15, prioritaires=2, differees=11, avec_dependance=0,
                                       expirees=0, replis=0, attente_max_ms=140)}

    def test_schema_nine_counts_settled_groups_once_and_separates_strategies(self):
        page = self.demand_page()
        zero = dict.fromkeys(journal.ORDER_KEYS, 0)
        late = dict(type="activite", phase="suite", mode="actif", page=page["page"], strategie="priorite",
                    trafic=dict.fromkeys(journal.TRAFFIC, 0),
                    ordonnancement=dict(zero, rafales=1, examinees=4, differees=4, avec_dependance=4,
                                        attente_max_ms=220, expirees=4))
        image = {**dict.fromkeys(journal.IMAGE_V9, 0), **IMAGE_V2, "strategie": "priorite"}
        for event in (PAGE, page, dict(page, onglet_masque=1, images_visibles_ms=0, ordonnancement=zero),
                      dict(page, strategie="demande", ordonnancement=zero, images_visibles_ms=912),
                      late, image):
            self.assertTrue(request("journal", event=event), event)
        report = journal.summary()
        self.assertEqual((report["schema"], report["anciens"], report["images"]), (9, 1, 1))
        diagnostic = report["modes"]["actif"]["diagnostic"]
        dispatch = diagnostic["ordonnancement"]
        self.assertEqual((dispatch["rafales"], dispatch["differees"], dispatch["expirees"]), (2, 15, 4))
        self.assertEqual(dispatch["attente_max_ms"]["n"], 2)
        demand, priority = (diagnostic["strategies"][k] for k in ("demande", "priorite"))
        self.assertEqual((priority["pages"], priority["visibles"], priority["avec_decalage"]), (2, 1, 1))
        self.assertEqual(priority["images_visibles_ms"]["mediane_ms"], 511)
        self.assertEqual(demand["images_visibles_ms"]["mediane_ms"], 912)
        output = subprocess.check_output([ELAN, "--stats"], text=True)
        self.assertIn("Priorité avant envoi", output)
        self.assertIn("Décalage maximal par relevé · médiane 180 ms · p90 220 ms · n=2", output)
        priority = output.split(journal.STRATEGIES["priorite"] + " · ")[1].split("À la demande · ")[0]
        self.assertIn("Images visibles · médiane 511 ms · p90 511 ms · n=1", priority)
        self.assertIn("Page chargée · médiane 810 ms · p90 810 ms · n=1", priority)
        self.assertNotIn("912 ms", priority)

    def test_mixed_application_counts_are_disjoint_and_keep_prior_schema_nine_records(self):
        page = self.demand_page()
        self.assertNotIn("avec_application", page["ordonnancement"])
        self.assertTrue(journal.record(page))
        order = dict(page["ordonnancement"], avec_dependance=2, avec_application=9)
        self.assertTrue(journal.record(dict(page, ordonnancement=order)))
        for wrong in (10, -1, True, "x"):
            self.assertFalse(journal.valid(dict(page, ordonnancement=dict(order, avec_application=wrong))))
        report = journal.summary()["modes"]["actif"]["diagnostic"]["ordonnancement"]
        self.assertEqual((report["differees"], report["avec_dependance"], report["avec_application"]), (22, 2, 9))

    def test_foreground_scheduling_excludes_pages_hidden_after_dispatch(self):
        page = self.demand_page()
        self.assertTrue(journal.record(dict(page, onglet_masque=1, images_visibles_ms=0)))
        diagnostic = journal.summary()["modes"]["actif"]["diagnostic"]
        row = diagnostic["strategies"]["priorite"]
        self.assertEqual((row["pages"], row["visibles"], row["avec_decalage"]), (1, 0, 0))
        self.assertEqual(row["charge_ms"]["n"], 0)
        self.assertEqual(diagnostic["ordonnancement"]["differees"], 11)

    def test_schema_nine_rejects_text_inconsistent_modes_or_impossible_order(self):
        page = self.demand_page()
        self.assertTrue(journal.valid(page))
        for fields in ({"url": "secret"}, {"rafales": True}, {"expirees": 12}, {"differees": 0},
                       {"avec_dependance": 11}, {"examinees": 65}, {"replis": 4}, {"rafales": 0}):
            self.assertFalse(journal.valid(dict(page, ordonnancement=dict(page["ordonnancement"], **fields))))
        for fields in ({"strategie": "secret"}, {"strategie": []}, {"strategie": "temoin"},
                       {"mode": "temoin"}, {"strategie": "demande"}, {"ordonnancement": None},
                       {"preconnexions": 1}, {"octets_retenus": 10}):
            self.assertFalse(journal.record(dict(page, **fields)))

    def test_first_paint_bound_pairs_only_visible_timings_in_the_same_mode_and_schema(self):
        self.assertTrue(journal.record(PAGE))
        self.assertNotIn("plafond_affichage", journal.summary(paint_bounds=True)["modes"]["actif"])
        rows = [
            dict(ttfb_ms=10, fcp_ms=100), dict(ttfb_ms=200, fcp_ms=400),
            dict(ttfb_ms=100, fcp_ms=120), dict(ttfb_ms=2, fcp_ms=100, onglet_masque=1),
            dict(ttfb_ms=0, fcp_ms=100), dict(ttfb_ms=25, fcp_ms=0), dict(ttfb_ms=10, fcp_ms=9),
            dict(ttfb_ms=5, fcp_ms=100, mode="temoin"), dict(ttfb_ms=25, fcp_ms=75, mode="temoin"),
        ]
        for timing in rows:
            self.assertTrue(journal.record(dict(PAGE_V2, **timing)))
        modes = journal.summary(paint_bounds=True)["modes"]
        self.assertEqual(modes["actif"]["plafond_affichage"], dict(n=3, mediane=2, dix_fois=1))
        self.assertEqual(modes["temoin"]["plafond_affichage"], dict(n=2, mediane=11.5, dix_fois=1))
        self.assertNotIn("plafond_affichage", request("bilan")["modes"]["actif"])
        output = subprocess.check_output([ELAN, "--stats"], text=True)
        self.assertIn("plafond théorique médian ×2,00", output)
        self.assertIn("Plafond ≥ ×10 sur 1/3", output)
        self.assertIn("plafond théorique médian ×11,50", output)

    def test_medians_and_nearest_rank_share_the_same_sorted_sample(self):
        values = journal._Metrics(timings=("first",), including_zero=("dns",))
        values.add({"first": 0, "dns": 0})
        self.assertEqual(values.report()["first"], {"n": 0, "mediane_ms": None, "p90_ms": None})
        for n in (7, 6, 13, 2):
            values.add({"first": n})
        self.assertEqual(values.report()["first"],
                         {"n": 4, "mediane_ms": 6, "p90_ms": 13})
        for n in range(10, 0, -1):
            values.add({"dns": n})
        self.assertEqual(values.report()["dns"], {"n": 11, "mediane_ms": 5, "p90_ms": 9})
        self.assertEqual(values.report()["first"]["n"], 4)

    def test_summary_changes_schema_without_mixing_modes_or_losing_bad_lines(self):
        counts = dict.fromkeys(journal.TRAFFIC, 0)
        late = dict(type="activite", mode="temoin", page=PAGE["page"], phase="suite",
                    trafic=dict(counts, images=2))
        view = dict(type="vue", mode="actif", page=PAGE["page"], issue="stable",
                    **dict.fromkeys(journal.VIEW_COUNTS | journal.VIEW_EXTRA, 0))
        view.update(duree_ms=700, premier_ms=100, stable_ms=500, ressources=1, js=1)
        for record in (PAGE, IMAGE, PAGE_V2, PAGE, {"type": "demarrage"}, late, IMAGE_V2, late, view,
                       dict(view, donnees=1, js=0, tronque=1, tronque_dom=1, stable_ms=300)):
            self.assertTrue(journal.record(record))
        with self.path.open("ab") as stream:
            stream.write(b"broken\n")
        result = journal.summary()
        self.assertEqual((result["schema"], result["anciens"], result["images"], result["lignes_ignorees"]),
                         (8, 5, 0, 1))
        active, control = (result["modes"][name] for name in journal.MODES)
        self.assertEqual(active["diagnostic"]["suite"]["images"], 0)
        self.assertEqual(control["diagnostic"]["suite"]["images"], 4)
        self.assertEqual(active["vues"]["documents"], 1)
        self.assertEqual(active["vues"]["stable_complet_ms"]["mediane_ms"], 500)
        self.assertEqual(active["vues"]["stable_ms"]["mediane_ms"], 400)
        for key in ("actif_js_ms", "actif_donnees_ms"):
            self.assertEqual(active["vues"][key], {"n": 1, "mediane_ms": 0, "p90_ms": 0})

    def test_request_batches_and_preexisting_data_are_separate(self):
        counts = dict.fromkeys(journal.TRAFFIC, 0)
        activity = dict(type="activite", page=PAGE["page"], mode="actif", phase="suite",
                        trafic=dict(counts, donnees=9, js=8))
        view = dict(type="vue", page=PAGE["page"], mode="actif", issue="stable",
                    **dict.fromkeys(journal.VIEW_COUNTS | journal.VIEW_EXTRA, 0))
        view.update(duree_ms=800, premier_ms=65, stable_ms=600, donnees_chevauchees=2,
                    chevauchement_ms=351, donnees_recentes=3)
        for row in (activity, dict(activity, phase="interrompue"), view,
                    dict(view, tronque=1, tronque_dom=1, stable_ms=250)):
            self.assertTrue(request("journal", event=row))
        for bad in (dict(activity, trafic=counts), dict(activity, trafic=dict(counts, js=True)),
                    dict(activity, trafic=dict(counts, url="secret")), dict(activity, phase="secret"),
                    dict(activity, mode="secret"), dict(activity, trafic=None),
                    dict(view, tronque=1), dict(view, tronque_dom=True), dict(view, donnees_recentes=129),
                    dict(view, chevauchement_ms=801), dict(view, donnees_chevauchees=0)):
            self.assertFalse(journal.record(bad), bad)
        report = request("bilan")
        self.assertEqual(report["schema"], 8)
        mode = report["modes"]["actif"]
        self.assertEqual(mode["pages"], 0)
        self.assertEqual(mode["diagnostic"]["suite"]["donnees"], 9)
        self.assertEqual(mode["diagnostic"]["interrompue"]["js"], 8)
        self.assertEqual(mode["vues"]["documents"], 1)
        self.assertEqual(mode["vues"]["stable_complet_ms"]["mediane_ms"], 600)
        self.assertEqual(mode["vues"]["tronque_dom"], 1)
        self.assertEqual(mode["vues"]["chevauchement_ms"]["n"], 2)
        self.assertNotIn("secret", self.path.read_text())

    def test_schema_eight_validates_diagnostics_before_storage(self):
        families = {k: dict.fromkeys(journal.FAMILY, 0) for k in journal.FAMILIES}
        families["css"].update(nombre=15, anticipes=1, octets=985000, inconnues=4)
        render = dict.fromkeys(journal.RENDER, 0)
        render.update(familles=families, html_octets=230)
        blank = dict.fromkeys(journal.DECISION_COUNTS, 0)
        blank.update(exclusions={}, non_lancees={})
        hints = dict.fromkeys(journal.PREDICTION, 0)
        hints.update(communs=1, communs_retrouves=1, octets_communs=10000, avant_html=1)
        nav = dict(mesuree=1, avant_requete_ms=28, redirections=1, redirections_ms=4, tls_ms=10, autre_ms=1)
        traffic = dict.fromkeys(journal.TRAFFIC, 0)
        page = {**dict.fromkeys(journal.PAGE_V8, 0), **PAGE_V2, "images_examinees": 4,
                "motifs_secondaires": {}, "rendu": render, "trafic": dict(traffic, css=4),
                "decisions": dict(js=blank, css=dict(blank, proposees=1), polices=blank),
                "navigation": nav, "anticipation": hints}
        image = {**dict.fromkeys(journal.IMAGE_V8, 0), **IMAGE_V2, "apres_bilan": 1}
        for row in (PAGE_V2, page, image):
            self.assertTrue(request("journal", event=row), row)
        for bad in (dict(page, trafic=dict(traffic, secret=1)), dict(page, navigation=dict(nav, tls_ms=24)),
                    dict(page, anticipation=dict(hints, communs=0)), dict(page, anticipation=dict(hints, avant_html=3)),
                    dict(page, anticipation=dict(hints, octets_communs=131073)), dict(page, anticipation=None),
                    dict(page, navigation=dict(nav, mesuree=0)), dict(image, apres_bilan=-1)):
            self.assertFalse(journal.record(bad), bad)
        result = journal.summary()
        self.assertEqual((result["schema"], result["anciens"], result["images_apres_bilan"]), (8, 1, 1))
        diag = result["modes"]["actif"]["diagnostic"]
        self.assertEqual(diag["initial"]["css"], 4)
        self.assertEqual(diag["navigation"]["avant_requete_ms"]["mediane_ms"], 28)
        self.assertEqual(diag["anticipation"]["communs_retrouves"], 1)
        self.assertIn("Fichiers communs", subprocess.check_output([ELAN, "--stats"], text=True))

    def test_views_stay_separate_from_pages_and_interrupted_measurements(self):
        view = dict(type="vue", page=PAGE["page"], mode="actif", issue="stable", duree_ms=820,
                    premier_ms=140, controle_ms=460, stable_ms=610, ressources=5, js=2, modules=1,
                    donnees=2, css=1, octets_visibles=4500, actif_js_ms=70, actif_donnees_ms=120,
                    attentes_images=1, tronque=0)
        self.assertTrue(journal.record(PAGE))
        for row in (view, dict(view, issue="remplacee", stable_ms=0, premier_ms=20),
                    dict(view, mode="temoin", attentes_images=0, controle_ms=0, stable_ms=800)):
            self.assertTrue(request("journal", event=row))
        for change in ({"path": "/secret"}, {"issue": "secret"}, {"mode": "secret"}, {"js": True},
                       {"ressources": 513}, {"ressources": 4}, {"duree_ms": 8001}, {"stable_ms": 0},
                       {"premier_ms": 0}, {"controle_ms": 611}, {"modules": 3}, {"mode": "temoin"},
                       {"tronque": -1}, {"actif_js_ms": 900}, {"issue": "masquee"}, {"page": "secret"}):
            self.assertFalse(journal.record(dict(view, **change)), change)
        report = request("bilan")
        self.assertEqual((report["schema"], report["anciens"], report["lignes_ignorees"]), (7, 1, 0))
        self.assertEqual(report["modes"]["actif"]["pages"], 0)
        active = report["modes"]["actif"]["vues"]
        self.assertEqual(active["issues"], {"stable": 1, "remplacee": 1})
        self.assertEqual(active["premier_ms"], {"n": 1, "mediane_ms": 140, "p90_ms": 140})
        self.assertEqual(active["modules"], 2)
        self.assertEqual(report["modes"]["temoin"]["vues"]["controle_ms"]["n"], 0)
        self.assertIn("1 stabilisées sur 2", subprocess.check_output([ELAN, "--stats"], text=True))
        self.assertNotIn("secret", self.path.read_text())

    def test_preload_decisions_conserve_requests_and_filter_sensitive_keys(self):
        groups = {key: dict.fromkeys(journal.FAMILY, 0) for key in journal.FAMILIES}
        groups["js"].update(nombre=15, avant=7, octets=985000, inconnues=4, anticipes=1)
        old = dict(PAGE_V2, mises_en_file=1, reprises=0, prioritaires=0, images_visibles_ms=0,
                   icones=1, images_examinees=4, admissibles=0, nouvelles_admissions=0, motifs_secondaires={},
                   attentes_rendu=1, rendu=dict(familles=groups, html_ms=75, html_octets=230,
                                               interactif_ms=500, dom_ms=520, lcp_ms=678, tronque=0))
        blank = dict.fromkeys(journal.DECISION_COUNTS, 0)
        blank.update(exclusions={}, non_lancees={})
        row = dict(blank, examinees=9, retenues=1, nouvelles=1, proposees=1,
                   lancees_nouvelles=1, exclusions={"cookie": 3, "integrite": 4, "en_cours": 1})
        page = dict(old, decisions=dict(js=row, polices=blank,
                    css=dict(blank, proposees=2, non_lancees={"deja_connue": 2})))
        image = dict(IMAGE_V2, prioritaire=1, file_ms=100, nouvelle_admission=0, attente_rendu=1,
                     dependances_en_cours=2)
        for event in (old, page, image, page):
            self.assertTrue(request("journal", event=event))
        for values in ({"examinees": 8}, {"examinees": True}, {"nouvelles": 2}, {"proposees": 0},
                       {"exclusions": {"token=secret": 8}}, {"non_lancees": {"cookie": 1}},
                       {"exclusions": {"prive": "secret"}}, {"exclusions": []}, {"lancees_nouvelles": 2},
                       {"exclusions": {"cookie": 8, "statut": 0}}, {"retenues": -1}, {"url": "secret"}):
            bad = dict(page["decisions"], js=dict(row, **values))
            self.assertFalse(journal.record(dict(page, decisions=bad)), values)
        for bad in (dict(page, mode="temoin"), dict(page, onglet_masque=1), dict(page, decisions={}),
                    dict(page, decisions=dict(page["decisions"], secret=blank)),
                    dict(image, dependances_en_cours=False), dict(page, decisions=None)):
            self.assertFalse(journal.record(bad))
        report = request("bilan")
        self.assertEqual((report["schema"], report["anciens"], report["lignes_ignorees"]), (6, 1, 0))
        self.assertEqual(report["assemblages"], 1)
        data = report["modes"]["actif"]["decisions"]
        self.assertEqual(data["js"]["examinees"], 18)
        self.assertEqual(data["js"]["lancees_nouvelles"], 2)
        self.assertEqual(data["js"]["exclusions"]["cookie envoyé"], 6)
        self.assertEqual(sum(data["css"]["non_lancees"].values()), 4)
        self.assertNotIn("secret", self.path.read_text())
        output = subprocess.check_output([ELAN, "--stats"], text=True)
        self.assertIn("2 retenues sur 18", output)
        self.assertIn("déjà découverte par Firefox", output)
        new_page = dict(page, controle_ms=490, modules=2, modules_anticipes=1)
        new_image = dict(image, attente_vue=1)
        self.assertTrue(journal.record(new_page))
        self.assertTrue(journal.record(new_image))
        for bad in (dict(new_page, modules=16), dict(new_page, modules_anticipes=2),
                    dict(new_page, controle_ms=False), dict(new_image, attente_rendu=0)):
            self.assertFalse(journal.record(bad))
        current = journal.summary()
        self.assertEqual((current["schema"], current["anciens"], current["assemblages"]), (7, 4, 1))
        self.assertEqual(current["modes"]["actif"]["controle_ms"]["mediane_ms"], 490)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.path = journal.path()
        self.previous = self.path.with_name(journal.PREVIOUS)
        self.assertTrue(self.path.is_relative_to(Path(folder.name)))

    def test_protocol_and_metrics(self):
        for event in ({"type": "demarrage"}, PAGE, dict(PAGE, charge_ms=901, fcp_ms=0),
                      dict(PAGE, mode="temoin", charge_ms=959, prechargements=0),
                      IMAGE, dict(IMAGE, issue="original", octets_lus=140000, octets_inseres=0)):
            self.assertTrue(request("journal", event=event))
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        event = json.loads(self.path.read_text().splitlines()[1])
        self.assertEqual(event.pop("schema"), 1)
        self.assertTrue(event.pop("utc").endswith("+00:00"))
        self.assertEqual(event, PAGE)
        report = request("bilan")
        self.assertEqual(report["modes"]["actif"]["charge_ms"], {"mediane_ms": 856, "p90_ms": 901, "n": 2})
        self.assertEqual(report["modes"]["actif"]["fcp_ms"]["n"], 1)
        self.assertEqual(report["modes"]["temoin"]["pages"], 1)
        self.assertEqual(report["octets_inutilises"], 200000)
        self.assertEqual(report["requetes"], 2)
        self.assertEqual(report["assemblages"], 1)
        self.assertEqual(report["images"], 2)
        self.assertEqual(report["replis"], {journal.OUTCOMES["original"]: 1})
        self.assertEqual(report["exclusions"][journal.SKIPS["taille"]], 24)

    def test_new_schema_separates_history_and_initial_samples(self):
        for event in (PAGE, IMAGE, PAGE_V2, IMAGE_V2,
                      dict(IMAGE_V2, issue="rapide", octets_inseres=0, octets_lus=0, requetes=0,
                           sonde_octets=0, temporisation=0)):
            self.assertTrue(request("journal", event=event))
        report = request("bilan")
        self.assertEqual(report["schema"], 2)
        self.assertEqual(report["anciens"], 2)
        self.assertEqual(report["lignes_ignorees"], 0)
        for k in ("images", "assemblages", "externes_assemblees", "temporisations", "rapides", "requetes"):
            self.assertEqual(report[k], 1, k)
        active = report["modes"]["actif"]
        self.assertEqual(active["pages"], 1)
        self.assertEqual(active["dns_ms"]["mediane_ms"], 0)
        self.assertEqual(active["pages_hors_budget"], 1)
        for k in ("images_externes", "preconnexions", "retrouves", "tailles_nulles", "ressources", *journal.BUDGET):
            self.assertEqual(active[k], PAGE_V2[k], k)
        self.assertIn("2 préconnexions", subprocess.check_output([ELAN, "--stats"], text=True))

    def test_scheduler_schema_and_compatibility(self):
        page = dict(PAGE_V2, mises_en_file=4, reprises=2, prioritaires=3, images_visibles_ms=741)
        image = dict(IMAGE_V2, prioritaire=1, file_ms=230)
        for event in (PAGE, PAGE_V2, IMAGE_V2, page, image):
            self.assertTrue(request("journal", event=event))
        for bad in (dict(page, reprises=5), dict(image, file_ms=2501), dict(image, prioritaire=2),
                    dict(page, images_visibles_ms="https://prive.invalid"), dict(PAGE_V2, reprises=0)):
            self.assertFalse(request("journal", event=bad))
        report = request("bilan")
        self.assertEqual(report["schema"], 3)
        self.assertEqual(report["anciens"], 3)
        self.assertEqual(report["lignes_ignorees"], 0)
        active = report["modes"]["actif"]
        self.assertEqual(active["images_visibles_ms"]["mediane_ms"], 741)
        for key in ("mises_en_file", "reprises", "prioritaires"):
            self.assertEqual(active[key], page[key])
        self.assertIn("4 mises en file", subprocess.check_output([ELAN, "--stats"], text=True))

    def test_coverage_is_strict_and_separate_from_history(self):
        old = dict(PAGE_V2, mises_en_file=0, reprises=0, prioritaires=0, images_visibles_ms=0)
        page = dict(old, icones=2, images_examinees=5, admissibles=2, nouvelles_admissions=1,
                    exclusions={"cookie": 2, "partage_absent": 1},
                    motifs_secondaires={"url_sensible": 1, "parametre_inconnu": 1})
        image = dict(IMAGE_V2, prioritaire=1, file_ms=110, nouvelle_admission=1)
        for event in (old, page, image, dict(image, issue="representation", octets_inseres=0)):
            self.assertTrue(request("journal", event=event))
        for bad in (dict(page, motifs_secondaires={"token=secret": 1}), dict(page, exclusions={"secret": 1}),
                    dict(page, motifs_secondaires={"cookie": True}), dict(page, images_examinees=3),
                    dict(page, motifs_secondaires={"cookie": 4}), dict(page, admissibles=6),
                    dict(page, mode="temoin"), dict(page, icones=-1), dict(page, nouvelles_admissions=3),
                    dict(page, motifs_secondaires="secret"), dict(image, nouvelle_admission=2)):
            self.assertFalse(request("journal", event=bad))
        report = request("bilan")
        self.assertEqual((report["schema"], report["anciens"], report["lignes_ignorees"]), (4, 1, 0))
        self.assertEqual(report["nouveaux_assemblages"], 1)
        self.assertEqual(sum(report["exclusions"].values()), 3)
        self.assertEqual(sum(report["motifs_secondaires"].values()), 2)
        self.assertNotIn("secret", self.path.read_text())
        text = subprocess.check_output([ELAN, "--stats"], text=True)
        self.assertIn("2 admissibles sur 5", text)
        self.assertIn("Autres obstacles", text)

    def test_render_metrics_and_strict_fixed_keys(self):
        old = dict(PAGE_V2, mises_en_file=1, reprises=0, prioritaires=0, images_visibles_ms=0,
                   icones=1, images_examinees=4, admissibles=0, nouvelles_admissions=0, motifs_secondaires={})
        groups = {key: dict.fromkeys(journal.FAMILY, 0) for key in journal.FAMILIES}
        groups["js"].update(nombre=15, avant=7, actif_ms=112, fin_ms=438, octets=985000, inconnues=4, anticipes=1)
        data = dict(familles=groups, html_ms=75, html_octets=230, interactif_ms=500,
                    dom_ms=520, lcp_ms=678, tronque=0)
        current = dict(old, rendu=data, attentes_rendu=1)
        image = dict(IMAGE_V2, prioritaire=1, file_ms=100, nouvelle_admission=0, attente_rendu=1)
        for event in (old, current, image):
            self.assertTrue(request("journal", event=event))
        for bad in (dict(current, attentes_rendu=2), dict(current, fcp_ms=0), dict(image, attente_rendu=2),
                    dict(current, ressources=16), dict(current, octets_visibles=0)):
            self.assertFalse(request("journal", event=bad))
        for bad in (dict(data, domaine="secret"), dict(data, familles=[]), dict(data, tronque=True),
                    dict(data, lcp_ms=-2), dict(data, familles={"secret": 4})):
            self.assertFalse(request("journal", event=dict(current, rendu=bad)))
        for values in ({"url": "secret"}, {"avant": 16}, {"actif_ms": 220}, {"fin_ms": "secret"},
                       {"octets": -2}, {"inconnues": 5}, {"anticipes": 3}):
            bad = dict(data, familles=dict(groups, js=dict(groups["js"], **values)))
            self.assertFalse(request("journal", event=dict(current, rendu=bad)))
        report = request("bilan")
        self.assertEqual((report["schema"], report["anciens"], report["assemblages"]), (5, 1, 1))
        summary = report["modes"]["actif"]["rendu"]
        self.assertEqual(summary["familles"]["js"]["actif_ms"]["mediane_ms"], 112)
        self.assertEqual(summary["familles"]["css"]["actif_ms"]["n"], 0)
        self.assertNotIn("secret", self.path.read_text())
        self.assertIn("JavaScript · 15 ressources", subprocess.check_output([ELAN, "--stats"], text=True))

    def test_reject_invalid_extended_metrics(self):
        for event in (dict(PAGE, images_externes=4), dict(PAGE_V2, onglet_masque=2),
                      dict(PAGE_V2, supplement_768=3), dict(PAGE_V2, octets_retenus=384*1024+1),
                      dict(PAGE_V2, octets_hors_budget=0), dict(PAGE_V2, hors_budget=49),
                      dict(PAGE_V2, retrouves=2), dict(PAGE_V2, preconnexions=3),
                      dict(IMAGE_V2, sonde_octets=500000), dict(IMAGE_V2, externe=True),
                      dict(IMAGE_V2, temporisation=2), dict(PAGE_V2, connexion_ms="secret")):
            self.assertFalse(request("journal", event=event))
        self.assertFalse(self.path.exists())

    def test_reject_unknown_secrets_and_non_numbers(self):
        secret = "https://secret.invalid/?prive=1234"
        for event in (None, [], {"type": "demarrage", "cookie": secret}, dict(PAGE, url=secret),
                      dict(PAGE, page=secret), dict(PAGE, exclusions={secret: 2}), dict(PAGE, mode=secret),
                      dict(IMAGE, issue=secret), dict(IMAGE, etag=secret), dict(IMAGE, octets_lus=-1),
                      dict(IMAGE, requetes=True), dict(PAGE, charge_ms=1.2), dict(PAGE, ttfb_ms=2**70)):
            with self.subTest(event=event):
                self.assertFalse(request("journal", event=event))
        self.assertFalse(self.path.exists())

    def test_rollover_clear_and_damaged_line(self):
        with patch.object(journal, "MAX_BYTES", 500):
            for _ in range(3):
                self.assertTrue(journal.record(PAGE))
            self.assertTrue(self.previous.is_file())
            self.assertEqual(journal.summary()["modes"]["actif"]["pages"], 2)
        with self.path.open("ab") as stream:
            stream.write(b"{garbage}\n")
        report = journal.summary()
        self.assertEqual(report["lignes_ignorees"], 1)
        self.assertEqual(report["modes"]["actif"]["pages"], 2)
        output = subprocess.check_output([ELAN, "--stats"], text=True)
        self.assertIn("810 ms", output)
        self.assertIn(str(self.path), output)
        subprocess.run([ELAN, "--effacer-journal"], check=True, capture_output=True)
        self.assertFalse(self.path.exists() or self.previous.exists())
        self.assertEqual(journal.summary()["images"], 0)

    def test_local_timing_experiment_only_reads_both_logs_and_emits_times(self):
        from .mesure_execution import measure

        self.assertTrue(journal.record(PAGE_V2))
        self.path.replace(self.previous)
        self.assertTrue(journal.record(dict(PAGE_V2, mode="temoin")))
        before = journal._snapshot()
        with tempfile.TemporaryDirectory() as root:
            host = Path(root) / "host"
            host.write_text(f"#!/bin/sh\nexec {shlex.quote(str(ELAN))} --hote-navigation\n")
            host.chmod(0o700)
            spec = (host, dict(os.environ, XDG_STATE_HOME=root), Path(root))
            with patch("sys.stderr") as progress:
                report = measure(dict(previous=spec, candidate=spec), None, pairs=1)
        self.assertEqual(journal._snapshot(), before)
        self.assertEqual(spec[1]["XDG_STATE_HOME"], root)
        self.assertEqual(set(report), {"metrics", "samples"})
        self.assertEqual(len(report["samples"]), 2)
        for row in report["samples"]:
            self.assertEqual(set(row), {"version", "pair", "launch_to_report_ms", "repeated_summary_ms"})
            progress.write.assert_any_call(json.dumps(row))

    def test_sequential_reader_validates_only_new_rows_and_returns_fresh_results(self):
        first = journal.SummaryReader()
        other = journal.SummaryReader()
        self.assertEqual(first.read(), journal.summary())
        for event in (PAGE, IMAGE, PAGE):
            self.assertTrue(journal.record(event))
        with patch.object(journal, "valid", wraps=journal.valid) as checked:
            initial = first.read()
            initial["modes"]["actif"]["pages"] = 1000
            self.assertEqual(first.read()["modes"]["actif"]["pages"], 2)
            self.assertEqual(checked.call_count, 3)
        self.assertEqual(other.read(), journal.summary())
        self.assertTrue(journal.record(PAGE_V2))
        with patch.object(journal, "valid", wraps=journal.valid) as checked:
            latest = first.read()
            self.assertEqual(checked.call_count, 1)
        self.assertEqual(latest, journal.summary())
        self.assertEqual(latest, other.read())
        self.assertEqual((latest["schema"], latest["anciens"]), (2, 3))

    def test_summary_rechecks_every_prefix_on_rotation_rewrite_and_clear(self):
        reader = journal.SummaryReader()
        with patch.object(journal, "MAX_BYTES", 500):
            for n in range(8):
                self.assertTrue(journal.record(dict(PAGE, fcp_ms=200 + n)))
                self.assertEqual(reader.read(), journal.summary())
        self.assertTrue(self.previous.exists())
        for path in (self.previous, self.path):
            old = path.stat()
            raw = path.read_bytes()
            self.assertIn(b'"charge_ms":810', raw)
            path.write_bytes(raw.replace(b'"charge_ms":810', b'"charge_ms":990'))
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertEqual(reader.read(), journal.summary())
        journal.clear()
        self.assertEqual(reader.read(), journal.summary())
        self.assertTrue(journal.record(IMAGE))
        self.assertEqual(reader.read(), journal.summary())

    def test_partial_line_and_permissions_are_rechecked_on_a_warm_read(self):
        reader = journal.SummaryReader()
        self.assertTrue(journal.record(PAGE))
        raw = self.path.read_bytes()
        self.path.write_bytes(raw[:-3])
        self.assertEqual(reader.read()["lignes_ignorees"], 1)
        with self.path.open("ab") as stream:
            stream.write(raw[-3:-1] + b"\r")
        self.assertEqual(reader.read(), journal.summary())
        with self.path.open("ab") as stream:
            stream.write(b"\n" + raw)
        self.assertEqual(reader.read(), journal.summary())
        self.path.chmod(0o644)
        with self.assertRaises(PermissionError):
            reader.read()
        self.path.chmod(0o600)
        self.assertEqual(reader.read(), journal.summary())
        self.path.unlink()
        self.path.symlink_to(self.previous)
        with self.assertRaises(PermissionError):
            reader.read()

    def test_private_directory_and_regular_file_only(self):
        self.path.parent.mkdir(mode=0o700)
        other = self.path.parent / "personnel"
        other.write_bytes(b"intact")
        other.chmod(0o600)
        for create in (self.path.symlink_to, self.path.hardlink_to):
            create(other)
            self.assertFalse(request("journal", event=PAGE))
            self.assertFalse(request("bilan"))
            self.assertTrue(request("ping"))
            self.path.unlink()
            self.assertEqual(other.read_bytes(), b"intact")
        self.path.parent.chmod(0o755)
        self.assertFalse(request("journal", event=PAGE))
        self.assertFalse(self.path.exists())

    def test_simultaneous_profiles(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertTrue(all(pool.map(journal.record, [IMAGE] * 90)))
        summary = journal.summary()
        self.assertEqual(summary["images"], 90)
        self.assertEqual(summary["lignes_ignorees"], 0)
