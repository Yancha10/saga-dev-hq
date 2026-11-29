# Plan: modo oscuro en Saga Studio

Texto libre para personas: contexto, decisiones y dudas. HQ solo lee el bloque `hq-plan`.

```hq-plan
[task]
goal = "Añadir modo oscuro a Saga Studio con conmutador en la barra superior"
profile = "auto"

[[subtask]]
id = "s1"
title = "Variables de color y conmutador"
class = "ui"
risk = "low"
files = ["src/styles/theme.css", "src/components/ThemeToggle.tsx"]
skills = ["design-taste-frontend"]

[[subtask]]
id = "s2"
title = "Guardar la preferencia del usuario"
class = "logic"
risk = "medium"
files = ["src/lib/preferences.ts", "src/lib/preferences.test.ts"]
skills = []
```
