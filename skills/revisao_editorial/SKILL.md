---
name: revisao_editorial
description: Rubrica carregada sob demanda pelo Agente Revisor para pontuar rascunhos de newsletter (0 a 10) e decidir aprovação ou ajustes.
---

# Skill: Revisão Editorial Crítica

Use esta rubrica sempre que avaliar um `RascunhoNewsletter`:

1. **Verificação de fontes (0–3 pts):** Todas as afirmações relevantes estão ancoradas no `DossiePesquisa`? Há alguma URL não autorizada?
2. **Clareza e ritmo (0–3 pts):** Os parágrafos são concisos e fáceis de escanear? Há excesso de jargão sem explicação?
3. **Tom anti-hype (0–2 pts):** O texto evitou clichês de IA e adjetivos exagerados?
4. **Estrutura completa (0–2 pts):** Seguiu o `docs/guia_editorial.md`?

## Regra de Decisão (`ParecerRevisao`)
- **Nota < 8:** defina `aprovado=false` e liste de **2 a 4 ajustes objetivos e acionáveis** em `ajustes_solicitados`.
- **Nota >= 8:** defina `aprovado=true` e marque `requer_aprovacao_editorial=true` para encaminhar ao editor humano.
