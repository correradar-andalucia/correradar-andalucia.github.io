"""Regresión P1: distinguir página rota de FAA de calendario realmente vacío.

Pruebas sin peticiones de red ni aumento del presupuesto de consultas.
"""
from datetime import date
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))

from captacion import (
    FAAUpstreamError, SOURCES, collect, faa_error_page,
    is_transient_failure, parse_faa
)
from persistencia import restore_missing
from salud_captacion import verificar_lecturas
from build import slugify, km_parse

TODAY=date(2026,11,29)
FAA=SOURCES["faa"]
ERROR_HTML='<main><p>Se ha producido un error.</p><a>Recargar</a></main>'
LIST_HTML=(
    '<div>PRÓXIMAS CARRERAS</div>'
    '<h2>13 DICIEMBRE 2026</h2>'
    '<h1>Media Maratón de Álora</h1>'
)
OLD={
    "fecha":"2026-12-13", "nombre":"Media Maratón de Álora",
    "localidad":"Álora", "provincia":"Málaga", "modalidad":"RUNNING",
    "origen":"faa", "fuente":FAA, "enlace":FAA,
    "slug":"media-maraton-de-alora-alora-2026-12-13",
    "consultado":"2026-11-27", "fecha_origen":"fuente",
    "distancia":"", "distancia_origen":"", "confirmada":False,
    "fuentes_origen":["faa"]
}


class FAAUpstreamErrorTests(unittest.TestCase):
    def test_pagina_error_inequivoca_y_no_falso_positivo(self):
        self.assertTrue(faa_error_page(ERROR_HTML))
        self.assertFalse(faa_error_page(
            '<div>PRÓXIMAS CARRERAS</div>'+ERROR_HTML))
        self.assertFalse(faa_error_page('<main>Se ha producido un error.</main>'))
        self.assertFalse(faa_error_page("<div>Calendario sin resultados</div>"))
        self.assertFalse(faa_error_page(LIST_HTML))
        self.assertEqual(len(parse_faa(LIST_HTML,TODAY)),1)
        self.assertTrue(is_transient_failure(
            FAAUpstreamError("FAA: página de error en lugar de calendario")))
        self.assertFalse(is_transient_failure(
            RuntimeError("FAA no contiene PROXIMAS CARRERAS")))

    def test_collect_con_error_http_200_sigue_permisos_y_no_reintenta(self):
        def fetch(url):
            self.assertEqual(url,FAA)
            return ERROR_HTML

        with (
            patch("captacion.fuentes_habilitadas",return_value={"faa"}),
            patch("captacion.fetch_if_permitted",side_effect=fetch) as reader,
            patch("globaltempo_feed.authorized",return_value=False),
            patch("globaltempo_feed.fetch_authorized_feed",
                  return_value=([],{"estado":"sin consulta automática"})),
            patch.dict(os.environ,{"CORRERADAR_FETCH":"1"})
        ):
            races,report=collect(TODAY)

        self.assertEqual(reader.call_count,1)
        self.assertEqual(races,[])
        entry=report["fuentes"]["faa"]
        self.assertEqual(entry["estado"],"no disponible")
        self.assertTrue(entry["fallo_temporal"])
        self.assertFalse(entry["acceso_restringido"])
        self.assertIn("página de error",entry["motivo"])
        self.assertNotIn("Recargar",str(report))  # ningún HTML en telemetría
        self.assertEqual(report["fuentes_con_consulta_habilitada"],1)
        self.assertEqual(len(report["nombres_fuentes_habilitadas"]),1)

    def test_respaldo_semanal_sin_simular_captacion_actual(self):
        report={
            "nombres_fuentes_habilitadas":["faa","dorsalchip"],
            "fuentes":{
                "faa":{"estado":"no disponible","fallo_temporal":True,
                       "acceso_restringido":False},
                "dorsalchip":{"estado":"leida","candidatas":0}
            }
        }
        alerts=verificar_lecturas([], [OLD],report,TODAY)
        self.assertNotIn("faa",alerts["sospechosas"])
        races=[]
        recovery=restore_missing(races,[OLD],report,slugify,km_parse,TODAY)
        self.assertEqual(recovery["recuperadas"],1)
        self.assertEqual(recovery["perdidas_residuales"],{})
        self.assertEqual(len(races),1)
        self.assertTrue(races[0]["respaldo_temporal"])
        self.assertEqual(races[0]["consultado"],"2026-11-27")
        self.assertEqual(races[0]["fecha_origen"],"catalogo")
        self.assertFalse(races[0]["confirmada"])
        # Al vencer 7 días, nunca revalidar automáticamente el dato.
        races=[]
        recovery=restore_missing(races,[OLD],report,slugify,km_parse,
                                 date(2026,12,6))
        self.assertEqual(recovery["recuperadas"],0)
        self.assertEqual(races,[])

    def test_calendario_vacio_sin_marcador_sigue_siendo_sospechoso(self):
        self.assertFalse(faa_error_page("<div>PRÓXIMAS CARRERAS</div>"))
        report={
            "nombres_fuentes_habilitadas":["faa"],
            "fuentes":{"faa":{"estado":"leida","candidatas":0}}
        }
        old=[{**OLD,"nombre":f"Carrera distinta {i}", "slug":f"carrera-distinta-{i}"}
             for i in range(3)]
        alerts=verificar_lecturas([],old,report,TODAY)
        self.assertIn("faa",alerts["sospechosas"])
        self.assertEqual(report["fuentes"]["faa"]["estado"],"lectura_sospechosa")


if __name__=="__main__":
    unittest.main()
