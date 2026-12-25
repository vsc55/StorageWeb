# Contribuir

¡Gracias por ayudar! Esta guía resume cómo proponer cambios. Las normas están en `CODING_STANDARDS.md` (el código) y `DESIGN_SYSTEM.md` (lo que se ve); el resto, en la documentación de desarrollo (`docs/desarrollo/`).

## Flujo

1. Abre un issue para hablar de cambios grandes antes de programarlos.
2. Crea una rama desde la principal: `feat/…`, `fix/…`, `docs/…`. Quien mantiene el proyecto trabaja directamente en `master`, con un commit por cambio terminado.
3. Prepara el entorno: `python tools/deps.py sync` (las dependencias fijadas: *Desarrollo → Dependencias fijadas* en la documentación), o la tarea de VS Code *crear entorno .venv*.
4. Haz el cambio **con sus tests y su documentación**.
5. Comprueba en local:
   ```bash
   ruff check
   python -m pytest -q
   python tools/gen_docs.py --check
   python tools/i18n.py check
   mkdocs build --strict
   node --test clients/vscode/test/*.test.js      # si tocas la extensión de VS Code (Node 18+, sin npm)
   ```
6. Abre un pull request describiendo qué cambia y por qué, y añade una entrada en `CHANGELOG.md` → *Sin publicar*.

## Qué se revisa

- [ ] Respeta las capas (`tests/unit/test_layers.py`): nada de Flask fuera de `web/`; los repositorios reciben la conexión.
- [ ] Las rutas y los nombres que vienen del usuario pasan por `resolve_inside` / `safe_filename`.
- [ ] Los permisos se comprueban en el servidor y las acciones relevantes se auditan.
- [ ] Tests: unitarios para la lógica y de integración para el HTTP.
- [ ] Cumple `CODING_STANDARDS.md` y, si se ve algo en pantalla, `DESIGN_SYSTEM.md`: reutiliza lo que hay y se llama como lo demás.
- [ ] Sus textos usan las palabras de siempre (`docs/desarrollo/TERMINOLOGY.md`).
- [ ] Textos visibles en inglés y con `_()`, catálogo actualizado (`tools/i18n.py update`) y traducido al español.
- [ ] Documentación actualizada (y referencia regenerada si cambian la configuración, la CLI o la API).
- [ ] Un ADR si es una decisión de arquitectura (`docs/arquitectura/decisiones/`).
- [ ] Una migración nueva si cambia el esquema; nunca se modifica una publicada.

## Commits

Mensajes en español, con un prefijo de tipo y una frase en presente que cuenta el resultado, no lo que se ha hecho: `fix: Las listas se buscan al escribir`, no «añadir búsqueda a las listas».

| Tipo | Para |
|---|---|
| `feat` | Algo nuevo que se puede hacer |
| `fix` | Algo que iba o se veía mal |
| `refactor` | El código o los nombres, sin cambiar lo que hace |
| `perf` | Lo mismo, más rápido |
| `docs`, `test` | Solo documentación, solo pruebas |
| `build`, `ci` | Dependencias y paquetes, los flujos de GitHub |
| `chore`, `release` | Mantenimiento del repositorio, publicar una versión |

## Seguridad

No informes de vulnerabilidades en issues públicos; consulta `SECURITY.md`.
