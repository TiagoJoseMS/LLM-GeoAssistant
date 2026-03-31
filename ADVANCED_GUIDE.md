# Guia de Uso Avançado — LLM-GeoAssistant para QGIS

Este guia apresenta técnicas avançadas e dicas para aproveitar ao máximo o plugin.

---

## Técnicas de Prompting Eficazes

### 1. Seja Específico e Contextual
❌ **Ruim**: "Analise isso"
✅ **Bom**: "Analise a distribuição espacial dos pontos na camada 'hospitais' e identifique clusters usando análise de densidade"

### 2. Divida Tarefas Complexas
Em vez de pedir tudo de uma vez, divida em etapas:
1. "Primeiro, verifique a qualidade dos dados da camada X"
2. "Agora calcule estatísticas descritivas"
3. "Por último, sugira visualizações apropriadas"

### 3. Especifique Formatos de Saída
```
"Liste os 10 municípios com maior população em formato de tabela markdown"
"Gere código Python comentado linha por linha"
"Explique em tópicos curtos e objetivos"
```

### 4. Reutilize o Contexto da Sessão
O plugin mantém as últimas 8 interações completas em memória. Use isso:
```
Você: "Analise a camada de municípios"
IA:   [resposta com estatísticas]
Você: "Agora filtre apenas os com população > 100 mil"
IA:   [usa contexto da resposta anterior — não precisa repetir o nome da camada]
```

---

## Gestão de Sessão

### Reset de Contexto
O histórico é zerado em três situações:
1. **Botão Limpar** — apaga memória e arquivo JSON; pede confirmação antes.
2. **Troca de provedor ou modelo** — reinicia automaticamente para garantir coerência.
3. **Reinício do QGIS sem Limpar** — o histórico é retomado automaticamente na próxima sessão.

Fechar o painel dock **não** apaga o histórico. Isso permite retomar a análise onde parou.

### Reutilização de Sessão
Use o histórico persistente para análises longas em dias diferentes:
- Deixe o contexto acumulado para dar continuidade a investigações complexas.
- Use **Limpar** apenas quando quiser começar uma análise completamente nova.

---

## Configuração de Modelos por Provedor

Cada provedor tem um ComboBox editável na janela de configuração. Você pode:
- **Escolher da lista** de modelos pré-cadastrados (atualizados em março/2026).
- **Digitar qualquer outro modelo** diretamente — o plugin aceita qualquer ID válido da API do provedor.

### Modelos disponíveis por provedor (março/2026)

**Google Gemini** (via Google AI Studio — gratuito com conta Google)
- `gemini-2.5-flash` — recomendado, melhor custo-benefício
- `gemini-3-flash-preview` — mais recente (preview)
- `gemini-3.1-flash-lite` — 500 req/dia, mais generoso
- `gemini-2.5-pro` — mais poderoso, limite menor

**Groq** (infraestrutura de alta velocidade — gratuito via console.groq.com)
- `llama-3.3-70b-versatile` — recomendado (Llama 3.3 da Meta)
- `meta-llama/llama-4-maverick-17b-128e-instruct` — Llama 4 (mais recente)
- `llama-3.1-8b-instant` — mais rápido e leve
- ⚠️ `llama3-70b-8192` foi **depreciado em maio/2025** — não use mais.

**Claude / Anthropic**
- `claude-sonnet-4-6` — recomendado
- `claude-opus-4-6` — mais poderoso
- `claude-haiku-4-5-20251001` — mais econômico

**OpenAI**
- `gpt-4.1-mini` — recomendado
- `gpt-4.1` — mais capaz
- `gpt-4o` — geração anterior

**DeepSeek**
- `deepseek-chat` — recomendado (V3.2)
- `deepseek-reasoner` — modo raciocínio

**Mistral**
- `mistral-small-latest` — recomendado
- `mistral-large-latest` — mais poderoso
- `codestral-latest` — especializado em código

**Together AI**
- `meta-llama/Llama-3.3-70B-Instruct-Turbo` — recomendado
- `Qwen/Qwen2.5-72B-Instruct-Turbo`

**Outra / Local** (Ollama, LM Studio ou qualquer endpoint OpenAI-compatível)
- `llama3.1:latest`, `mistral:latest`, `gemma3:latest`, `phi4:latest`

---

## Exportação de Métricas de Qualidade

O plugin registra automaticamente métricas de cada execução de código:
- Provedor e modelo utilizados
- Se a primeira tentativa foi bem-sucedida
- Se a auto-correção foi acionada e qual foi o resultado
- Tempo de execução em milissegundos
- Padrão de erro detectado (quando ocorre falha)

Para acessar as métricas:
1. Clique em **Exportar** no toolbar do plugin.
2. Selecione **📊 Métricas de Execução (JSON)**.
3. A janela exibe um resumo por provedor e permite salvar o JSON completo.

O arquivo JSON é salvo automaticamente em:
```
Windows: C:\Users\[usuario]\AppData\Roaming\QGIS\QGIS3\profiles\default\ia_assistant\execution_metrics.json
Linux/Mac: ~/.local/share/QGIS/QGIS3/profiles/default/ia_assistant/execution_metrics.json
```

As métricas **não** são apagadas pelo botão Limpar — acumulam entre sessões para análise comparativa.

---

## Configurações Recomendadas por Cenário

### Exploração Inicial (dados desconhecidos)
- Compartilhar metadados: ✅ SIM
- Compartilhar dados das feições: ⚠️ NÃO (inicialmente)
- Análise espacial: ✅ SIM
- Limite de amostras: 5 a 10

### Análise Detalhada (dados confiáveis)
- Compartilhar metadados: ✅ SIM
- Compartilhar dados das feições: ✅ SIM
- Análise espacial: ✅ SIM
- Limite de amostras: 50 a 100

### Geração de Código
- Compartilhar metadados: ✅ SIM
- Compartilhar dados das feições: ⚠️ Apenas amostras pequenas
- Análise espacial: ✅ SIM
- Limite de amostras: 3 a 5 (apenas para estrutura)

### Dados Sensíveis ou Sigilosos
- Compartilhar metadados: ✅ SIM (sem dados)
- Compartilhar dados das feições: ❌ NÃO
- Análise espacial: Apenas estatísticas gerais
- Provedor: **API Local obrigatório** (Ollama ou LM Studio — sem transmissão pela internet)

---

## Casos de Uso Avançados

### Análise de Qualidade de Dados
```
"Crie um relatório de qualidade completo para a camada 'rodovias' incluindo:
- Geometrias inválidas ou vazias
- Campos com valores nulos (% por campo)
- Duplicatas baseadas no campo 'codigo'
- Inconsistências no campo 'tipo' (valores únicos)
- Sugestões de correção"
```

### Automação de Workflows
```
"Gere um script PyQGIS que:
1. Carregue todos os shapefiles de uma pasta
2. Reprojetar para SIRGAS 2000 (EPSG:31983)
3. Salve como GeoPackage
4. Registre log de erros"
```

### Análise Espacial Avançada
```
"Usando as camadas 'cidades' e 'rios', determine:
- Quais cidades estão a menos de 5 km de um rio
- Calcule a distância média de cada cidade ao rio mais próximo
- Identifique cidades em áreas de risco (buffer de 1 km dos rios)"
```

---

## Comparação de Provedores Gratuitos

| Provedor | Velocidade | Qualidade de Código | Limite Gratuito | Privacidade |
|---|---|---|---|---|
| **Gemini 2.5 Flash** | ⭐⭐⭐ | ⭐⭐⭐⭐ | ~20 req/dia (modelo) | ⭐⭐ |
| **Groq / Llama 3.3** | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ~14.400 req/dia | ⭐⭐ |
| **Local (Ollama)** | ⭐⭐⭐ | ⭐⭐⭐ | Ilimitado | ⭐⭐⭐⭐⭐ |

> **Gemini** é obtido via [Google AI Studio](https://aistudio.google.com/) com conta Google comum — sem custo financeiro.
> **Groq** é obtido via [console.groq.com](https://console.groq.com/) sem cartão de crédito. O modelo que roda no Groq é o **Llama 3.3 da Meta AI** (open source).

---

## Troubleshooting

### Respostas genéricas demais
- Aumente o limite de amostras.
- Ative o compartilhamento de dados das feições.
- Seja mais específico no prompt — mencione o nome da camada e o campo relevante.

### Código gerado com erros
O plugin tenta auto-correção automática (1 tentativa). Se ainda falhar:
- Copie o código com "📋 Copiar Código" e cole no Console Python do QGIS para depuração manual.
- Envie a mensagem de erro para o chat: "Ocorreu este erro: [colar erro]. Como corrigir?"

### Modelo depreciado no Groq
Se aparecer erro de modelo inválido com o Groq, vá em **Configurar API → Groq** e troque o modelo para `llama-3.3-70b-versatile`.

### Limite de requisições atingido (Gemini)
Troque temporariamente o modelo para `gemini-3.1-flash-lite` (500 req/dia) ou `gemini-2.5-flash-lite` em **Configurar API → Gemini**.

---

## Recursos Complementares

- [PyQGIS Cookbook](https://docs.qgis.org/testing/en/docs/pyqgis_developer_cookbook/)
- [QGIS Python API](https://qgis.org/pyqgis/)
- [Guia de Prompt Engineering](https://www.promptingguide.ai/)
- [Google AI Studio](https://aistudio.google.com/) — API Gemini gratuita
- [Console Groq](https://console.groq.com/) — API Llama gratuita

---

**Desenvolvido como projeto de Mestrado em Ciência e Sistemas de Informação Geográfica**
**NOVA Information Management School — Aluno 20240619 — Tiago José Moraes da Silva**
