# Escenarios

Invariantes que se comprueban recorriendo los registros (URLs, nodos de las
páginas publicadas, modelos): un componente nuevo entra solo. Salen de las listas
de djodo y djgentelella-editor (dic. 2026). Corren con `make test`; solos:
`cd demo && python manage.py test demoapp.tests.scenarios`.

Regla: una prueba de escenario se acepta cuando falla al romper la regla que nombra.

## Hecho

| Invariante | Prueba | Mutación que la hace fallar |
|---|---|---|
| Entradas absurdas dan 4xx, nunca 500 | `test_hostile` | halló 7 respuestas 500 reales |
| Nada de otro Site por un endpoint o página | `test_sites` | `site_q` sin filtro |
| Sin permiso no se ve nada, sin el permiso de página | `test_roles` | `AllPermissionByAction` siempre sí |
| Quien solo mira no cambia nada | `test_roles` | la misma |
| Un GET no escribe | `test_roles` | sin mutar |
| `import(export(menú))` igual, dos veces | `test_roles` | halló el menú del demo no reimportable |

| Dos personas a la vez: un resultado, nada doble | `test_concurrency` (PostgreSQL, MySQL) | halló publicar flujo e importar menú |

Actualización 0.7.1 a 0.8.0 con flujos y tareas abiertas: 12 comprobaciones en SQLite,
PostgreSQL y MySQL, hechas a mano (dic. 2026), no automatizadas.

## Cubierto por otras pruebas
Conflictos de edición (Locking, CrudClassicLock, Selenium `test_locking`),
columnas ocultas (ReleaseReview080, RegionComponents), wizard y borradores,
quórum y plazos de flujos, subidas reanudadas, caché de página, `meta.parent` y Site.

## Pendiente, por prioridad
1. **Historias largas en navegador:** beca (wizard, devolución, comité, aviso),
   compra con topes, expediente con cinco roles, dos clientes con los mismos nombres.
2. **Columna oculta × canal** recorriendo componentes: ver, filtrar, ordenar, buscar,
   facetas, exportar, deducir por conteos.
3. **Quitar un rol con la sesión abierta**, por todos los canales.
4. **Dependencia caída:** correo, broker, caché, fuente. Solo fuente y broker.
5. **Coherencia:** tabla, métrica, gráfico y exportación suman lo mismo.
6. **Despliegue:** `DEBUG=False`, `ManifestStaticFilesStorage`, `SCRIPT_NAME`, CSP.
7. **Consultas constantes** con 3 y 300 relaciones en cada componente.
8. **Entorno:** `USE_TZ=False`, 29 de febrero y fin de año, es-CR.

## Fuera, con motivo
- Firefox, Safari, lector de pantalla y zoom: manual, no hay infraestructura.
- 100 000 filas y carga: es una medición (`make memprofile`), no una prueba.
- Roles por App, reportes y automatizaciones: viven en djodo.
- Generación de código desde títulos hostiles: vive en el editor.
