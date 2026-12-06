import re
from typing import Dict, Literal, Tuple

SupportedLanguage = Literal["pt", "it", "en", "es", "fr", "de"]

_LANGUAGE_LABELS: Dict[SupportedLanguage, Dict[SupportedLanguage, str]] = {
    "pt": {"pt": "Português (PT-BR)", "it": "Italiano", "en": "Inglês", "es": "Espanhol", "fr": "Francês", "de": "Alemão"},
    "it": {"pt": "Portoghese", "it": "Italiano", "en": "Inglese", "es": "Spagnolo", "fr": "Francese", "de": "Tedesco"},
    "en": {"pt": "Portuguese", "it": "Italian", "en": "English", "es": "Spanish", "fr": "French", "de": "German"},
    "es": {"pt": "Portugués", "it": "Italiano", "en": "Inglés", "es": "Español", "fr": "Francés", "de": "Alemán"},
    "fr": {"pt": "Portugais", "it": "Italien", "en": "Anglais", "es": "Espagnol", "fr": "Français", "de": "Allemand"},
    "de": {"pt": "Portugiesisch", "it": "Italienisch", "en": "Englisch", "es": "Spanisch", "fr": "Französisch", "de": "Deutsch"},
}

_LEXICONS: Dict[SupportedLanguage, set[str]] = {
    "pt": {
        "o", "a", "os", "as", "do", "da", "dos", "das", "no", "na", "nos", "nas", "ao", "aos",
        "por", "para", "com", "sem", "em", "entre", "sobre", "até", "ate", "de",
        "qual", "quais", "quantos", "quantas", "quanto", "quanta", "quantidade", "produto",
        "produtos", "vendas", "venda", "vendido", "vendidos", "vendida", "vendidas",
        "ultimo", "último", "ultima", "última", "ultimos", "últimos", "ultimas", "últimas",
        "semestre", "trimestre", "mes", "mês", "meses", "ano", "anos", "dia", "dias",
        "mais", "menos", "maior", "maiores", "menor", "menores", "melhor", "melhores",
        "media", "média", "mediana", "soma", "total", "contagem", "categoria", "categorias",
        "loja", "lojas", "cidade", "cidades", "grafico", "gráfico", "relatorio", "relatório",
        "mostre", "liste", "gere", "calcule", "analise", "quero", "nao", "não", "sao", "são",
        "foi", "foram", "tem", "tinha", "cada", "faturamento", "receita", "lucro",
    },
    "it": {
        "il", "lo", "la", "i", "gli", "le", "del", "dello", "della", "dei", "degli", "delle",
        "nel", "nello", "nella", "nei", "negli", "nelle", "sul", "sulla", "dal", "dalla",
        "per", "con", "senza", "tra", "fra", "su", "di", "da", "a", "in",
        "quale", "quali", "quanto", "quanta", "quanti", "quante", "quantita", "quantità",
        "prodotto", "prodotti", "vendite", "vendita", "venduto", "venduti", "venduta", "vendute",
        "ultimo", "ultima", "ultimi", "ultime", "semestre", "trimestre", "mese", "mesi",
        "anno", "anni", "giorno", "giorni", "piu", "più", "meno", "maggiore", "minore",
        "migliori", "media", "mediana", "somma", "totale", "conteggio", "categoria", "categorie",
        "negozio", "negozi", "citta", "città", "grafico", "rapporto", "mostra", "elenca",
        "calcola", "analizza", "voglio", "sono", "stato", "ogni", "fatturato", "ricavi",
    },
    "en": {
        "the", "of", "in", "on", "at", "by", "for", "with", "from", "to", "and", "or",
        "what", "which", "how", "many", "much", "show", "list", "give", "find", "calculate",
        "product", "products", "sales", "sold", "quantity", "amount", "revenue", "profit",
        "last", "recent", "past", "semester", "quarter", "month", "months", "year", "years",
        "day", "days", "most", "least", "highest", "lowest", "best", "worst", "average",
        "mean", "median", "sum", "count", "chart", "plot", "graph", "report", "between",
    },
    "es": {
        "el", "la", "los", "las", "del", "al", "en", "por", "para", "con", "sin", "entre",
        "cual", "cuales", "cuál", "cuáles", "cuanto", "cuánto", "cuantos", "cuántos",
        "cantidad", "producto", "productos", "ventas", "venta", "vendido", "vendidos",
        "ultimo", "último", "ultima", "última", "ultimos", "últimos", "semestre", "trimestre",
        "mes", "meses", "año", "años", "dia", "día", "dias", "días", "mas", "más", "menos",
        "mayor", "mayores", "menor", "menores", "mejor", "mejores", "promedio", "media",
        "suma", "grafico", "gráfico", "informe", "muestra", "calcula", "son", "hay", "cada",
    },
    "fr": {
        "le", "la", "les", "du", "des", "au", "aux", "dans", "pour", "par", "avec", "sans",
        "quel", "quels", "quelle", "quelles", "combien", "quantite", "quantité", "produit",
        "produits", "ventes", "vente", "vendu", "vendus", "dernier", "derniere", "dernière",
        "semestre", "trimestre", "mois", "annee", "année", "jour", "jours", "plus", "moins",
        "meilleur", "meilleurs", "moyenne", "somme", "graphique", "rapport", "montre", "sont",
    },
    "de": {
        "der", "die", "das", "den", "dem", "des", "im", "in", "am", "an", "auf", "bei",
        "mit", "von", "zu", "für", "fur", "nach", "und", "oder", "was", "welche", "welcher",
        "wie", "viele", "menge", "produkt", "produkte", "verkauf", "verkäufe", "verkauft",
        "letzten", "letzte", "halbjahr", "quartal", "monat", "monate", "jahr", "jahre",
        "tag", "tage", "mehr", "weniger", "meistverkauften", "durchschnitt", "summe",
        "diagramm", "bericht", "zeige", "sind", "pro",
    },
}

_STOPWORD_TIEBREAKERS: Dict[SupportedLanguage, set[str]] = {
    "pt": {"no", "na", "nos", "nas", "do", "da", "dos", "das", "ao", "pelo", "pela", "quais", "quantos", "nao", "não", "sao", "são", "produto", "vendas", "quantidade"},
    "it": {"nel", "nello", "nella", "nei", "negli", "nelle", "il", "lo", "gli", "del", "della", "dei", "delle", "quali", "sono", "prodotti", "vendite", "piu", "più", "citta", "città"},
    "en": {"the", "which", "what", "how", "products", "sales", "between", "from"},
    "es": {"los", "las", "del", "mas", "más", "cuáles", "cuales", "año", "años"},
    "fr": {"les", "des", "aux", "dans", "quels", "quelles", "plus", "dernier"},
    "de": {"der", "die", "das", "im", "nach", "sind", "produkte", "halbjahr"},
}


def detect_language(text: str) -> SupportedLanguage:
    """
    Deterministically detect user query language ('pt', 'it', 'en', 'es', 'fr', 'de').
    Strips snake_case dataset identifiers before scoring so English column names
    like 'bottles_sold' never bias non-English queries toward English.
    """
    if not text or not text.strip():
        return "en"

    cleaned = re.sub(r"\b[a-zA-Z]+(?:_[a-zA-Z0-9]+)+\b", " ", text)
    lowered = cleaned.lower()

    scores: Dict[SupportedLanguage, int] = {"pt": 0, "it": 0, "en": 0, "es": 0, "fr": 0, "de": 0}

    # Strong orthography / diacritic / elision cues
    scores["pt"] += len(re.findall(r"[ãõçêô]", lowered)) * 3
    scores["pt"] += len(re.findall(r"(?:ão|ões|ções)\b", lowered)) * 4
    scores["it"] += len(re.findall(r"[àèìòù]", lowered)) * 2
    scores["it"] += len(re.findall(r"\b(?:dell'|nell'|all'|sull'|dall'|quest'|città|quantità|più)\b", lowered)) * 4
    scores["es"] += len(re.findall(r"[ñ¿¡]", lowered)) * 4
    scores["es"] += len(re.findall(r"ción\b", lowered)) * 3
    scores["fr"] += len(re.findall(r"\b(?:d'|l'|qu'|aujourd'hui)", lowered)) * 2
    scores["fr"] += len(re.findall(r"[œæ]", lowered)) * 4
    scores["fr"] += len(re.findall(r"é", lowered))
    scores["de"] += len(re.findall(r"[äöüß]", lowered)) * 4

    tokens = re.findall(r"[^\W\d_]+", lowered, flags=re.UNICODE)
    for tok in tokens:
        for lang, vocab in _LEXICONS.items():
            if tok in vocab:
                scores[lang] += 2 if tok in _STOPWORD_TIEBREAKERS[lang] else 1

    best_lang: SupportedLanguage = "en"
    best_score = 0
    # Deterministic precedence on ties prioritizes non-English cues first only when > 0
    for lang in ("pt", "it", "es", "fr", "de", "en"):
        if scores[lang] > best_score:
            best_score = scores[lang]
            best_lang = lang
    return best_lang


def build_analyst_verbalization_prompts(
    language: str,
    user_question: str,
    preview_rows_json: str,
    preview_count: int,
    total_count: int,
    dossier_json: str,
    *,
    has_correlation: bool = False,
    is_composite: bool = False,
) -> Tuple[str, str]:
    """Return (system_prompt, user_prompt) strictly authored in the target user language."""
    lang: SupportedLanguage = language if language in _LANGUAGE_LABELS else "en"

    length_pt = "Máximo de 8 frases ou lista objetiva cobrindo TODAS as subperguntas e comparações. Confira cada entidade pelo nome exato para nunca trocar valores entre itens." if is_composite else "Máximo de 5 frases (ou lista numerada concisa para top-N)."
    length_it = "Massimo 8 frasi o elenco sintetico che risponda a TUTTE le sotto-domande e ai confronti. Verifica il nome esatto di ogni entità senza scambiare i valori." if is_composite else "Massimo 5 frasi (o elenco numerato sintetico per classifiche top-N)."
    length_en = "Maximum 8 sentences or concise bullets answering ALL sub-questions and comparisons. Match each entity name strictly so values are never swapped across rows." if is_composite else "Maximum 5 sentences (or a concise numbered list for top-N)."
    length_es = "Máximo 8 oraciones o lista concisa respondiendo TODAS las subpreguntas." if is_composite else "Máximo 5 oraciones (o lista numerada concisa para top-N)."
    length_fr = "Maximum 8 phrases ou liste concise répondant à TOUTES les sous-questions." if is_composite else "Maximum 5 phrases (ou liste numérotée concise)."
    length_de = "Maximal 8 Sätze oder kurze Liste, die ALLE Teilfragen beantwortet." if is_composite else "Maximal 5 Sätze (oder kurze nummerierte Liste)."

    corr_pt = " Se houver correlação com spurious_risk=true, alerte que correlação não implica causalidade." if has_correlation else ""
    corr_it = " Se è presente una correlazione con spurious_risk=true, avvisa che non implica causalità." if has_correlation else ""
    corr_en = " If correlation is reported with spurious_risk=true, warn against assuming causality." if has_correlation else ""
    corr_es = " Si hay correlación con spurious_risk=true, advierte que no implica causalidad." if has_correlation else ""
    corr_fr = " Si spurious_risk=true est signalé, précisez que corrélation n'est pas causalité." if has_correlation else ""
    corr_de = " Bei spurious_risk=true weisen Sie darauf hin, dass Korrelation keine Kausalität bedeutet." if has_correlation else ""

    templates: Dict[SupportedLanguage, Tuple[str, str]] = {
        "pt": (
            "Você é um Analista Sênior de BI do 'The Council'.\n"
            "REGRA DE IDIOMA OBRIGATÓRIA: Responda EXCLUSIVAMENTE em Português (PT-BR), sem misturar palavras em inglês na prosa (exceto nomes próprios de produtos/colunas), mesmo que os dados estejam em inglês.\n"
            "Baseie sua resposta estritamente nos Resultados da Consulta e no Dossiê Estatístico abaixo.\n"
            f"Regras: {length_pt} Cite números exatos e entidades dos resultados. "
            "Se truncated_by_limit=true, NUNCA afirme que os itens retornados representam 100% do dataset ou do período."
            f"{corr_pt} NUNCA retorne JSON, chaves {{}} ou blocos de código markdown.",
            f"PERGUNTA DO USUÁRIO: {user_question}\n\n"
            f"RESULTADOS DA CONSULTA (mostrando {preview_count} de {total_count} linhas):\n{preview_rows_json}\n\n"
            f"DOSSIÊ ESTATÍSTICO:\n{dossier_json}",
        ),
        "it": (
            "Sei un Analista Senior di BI di 'The Council'.\n"
            "REGOLA LINGUISTICA OBBLIGATORIA: Rispondi ESCLUSIVAMENTE in Italiano, senza mescolare parole inglesi nella prosa (salvo nomi propri di prodotti/colonne), anche se i dati sono in inglese.\n"
            "Basati rigorosamente sui Risultati della Query e sul Dossier Statistico qui sotto (non passare mai all'inglese).\n"
            f"Regole: {length_it} Cita numeri esatti ed entità presenti nei risultati. "
            "Se truncated_by_limit=true, NON affermare MAI che i record restituiti rappresentano il 100% del dataset o del periodo."
            f"{corr_it} NON restituire MAI JSON, parentesi graffe {{}} o blocchi di codice markdown.",
            f"DOMANDA DELL'UTENTE: {user_question}\n\n"
            f"RISULTATI DELLA QUERY (primi {preview_count} di {total_count} record):\n{preview_rows_json}\n\n"
            f"DOSSIER STATISTICO:\n{dossier_json}",
        ),
        "en": (
            "You are a Senior BI Analyst for 'The Council'.\n"
            "MANDATORY LANGUAGE RULE: Respond EXCLUSIVELY in English.\n"
            "Base your answer strictly on the computed Query Results and Statistical Dossier below.\n"
            f"Rules: {length_en} Cite exact numbers and entities from the results. "
            "If truncated_by_limit=true, NEVER claim the returned rows represent 100% of the dataset or period."
            f"{corr_en} NEVER output JSON, curly braces {{}}, or markdown code blocks.",
            f"USER QUESTION: {user_question}\n\n"
            f"QUERY RESULTS (showing {preview_count} of {total_count} rows):\n{preview_rows_json}\n\n"
            f"STATISTICAL DOSSIER:\n{dossier_json}",
        ),
        "es": (
            "Eres un Analista Senior de BI de 'The Council'.\n"
            "REGLA OBLIGATORIA DE IDIOMA: Responde EXCLUSIVAMENTE en Español, aunque los nombres de columnas o valores del dataset estén en inglés.\n"
            "Basa tu respuesta estrictamente en los Resultados de la Consulta y el Dossier Estadístico.\n"
            f"Reglas: {length_es} Cita cifras exactas y entidades de los resultados. "
            "Si truncated_by_limit=true, NUNCA afirmes que las filas devueltas son el 100% del periodo."
            f"{corr_es} NUNCA devuelvas JSON, llaves {{}} ni bloques de código markdown.",
            f"PREGUNTA DEL USUARIO: {user_question}\n\n"
            f"RESULTADOS DE LA CONSULTA (mostrando {preview_count} de {total_count} filas):\n{preview_rows_json}\n\n"
            f"DOSSIER ESTADÍSTICO:\n{dossier_json}",
        ),
        "fr": (
            "Vous êtes un Analyste BI Senior pour 'The Council'.\n"
            "RÈGLE DE LANGUE OBLIGATOIRE : Répondez EXCLUSIVEMENT en Français, même si les noms de colonnes ou les valeurs sont en anglais.\n"
            "Fondez votre réponse strictement sur les Résultats de la Requête et le Dossier Statistique.\n"
            f"Règles : {length_fr} Citez les chiffres exacts et les entités. "
            "Si truncated_by_limit=true, ne dites JAMAIS que ces lignes représentent 100% de la période."
            f"{corr_fr} NE JAMAIS renvoyer de JSON, d'accolades {{}} ou de blocs de code markdown.",
            f"QUESTION UTILISATEUR : {user_question}\n\n"
            f"RÉSULTATS DE LA REQUÊTE ({preview_count} sur {total_count} lignes) :\n{preview_rows_json}\n\n"
            f"DOSSIER STATISTIQUE :\n{dossier_json}",
        ),
        "de": (
            "Sie sind Senior BI Analyst für 'The Council'.\n"
            "VERPFLICHTENDE SPRACHREGEL: Antworten Sie AUSSCHLIESSLICH auf Deutsch, auch wenn Spaltennamen oder Werte auf Englisch sind.\n"
            "Stützen Sie Ihre Antwort strikt auf die Abfrageergebnisse und das Statistische Dossier.\n"
            f"Regeln: {length_de} Nennen Sie exakte Zahlen und Entitäten. "
            "Bei truncated_by_limit=true behaupten Sie NIEMALS, dies seien 100% des Zeitraums."
            f"{corr_de} Geben Sie NIEMALS JSON, geschweifte Klammern {{}} oder Markdown-Codeblöcke aus.",
            f"BENUTZERFRAGE: {user_question}\n\n"
            f"ABFRAGEERGEBNISSE ({preview_count} von {total_count} Zeilen):\n{preview_rows_json}\n\n"
            f"STATISTISCHES DOSSIER:\n{dossier_json}",
        ),
    }
    return templates[lang]


def format_chart_description(language: str, chart_type: str, y_axis: str, x_axis: str) -> str:
    lang: SupportedLanguage = language if language in _LANGUAGE_LABELS else "en"
    patterns: Dict[SupportedLanguage, str] = {
        "pt": f"Gráfico {chart_type} exibindo {y_axis} por {x_axis}.",
        "it": f"Grafico {chart_type} che mostra {y_axis} per {x_axis}.",
        "en": f"{chart_type.capitalize()} chart showing {y_axis} by {x_axis}.",
        "es": f"Gráfico {chart_type} que muestra {y_axis} por {x_axis}.",
        "fr": f"Graphique {chart_type} affichant {y_axis} par {x_axis}.",
        "de": f"{chart_type.capitalize()}-Diagramm mit {y_axis} nach {x_axis}.",
    }
    return patterns[lang]


_LOCALIZED_MESSAGES: Dict[str, Dict[SupportedLanguage, str]] = {
    "no_active_file_analyst": {
        "pt": "Sou o Analista. Por favor, envie um dataset para que eu possa analisá-lo.",
        "it": "Sono l'Analista. Carica un dataset per consentirmi di analizzarlo.",
        "en": "I am the Analyst. Please upload a dataset so I can analyze it.",
        "es": "Soy el Analista. Por favor, sube un dataset para que pueda analizarlo.",
        "fr": "Je suis l'Analyste. Veuillez charger un jeu de données pour que je puisse l'analyser.",
        "de": "Ich bin der Analyst. Bitte laden Sie einen Datensatz hoch, damit ich ihn analysieren kann.",
    },
    "no_active_file_designer": {
        "pt": "Preciso de um dataset para criar um gráfico. Envie um arquivo primeiro.",
        "it": "Ho bisogno di un dataset per creare un grafico. Carica prima un file.",
        "en": "I need a dataset to create a chart. Please upload a file first.",
        "es": "Necesito un dataset para crear un gráfico. Sube un archivo primero.",
        "fr": "J'ai besoin d'un jeu de données pour créer un graphique. Importez d'abord un fichier.",
        "de": "Ich benötige einen Datensatz, um ein Diagramm zu erstellen. Bitte laden Sie zuerst eine Datei hoch.",
    },
    "analysis_error": {
        "pt": "Erro ao executar a análise: {error}",
        "it": "Errore durante l'esecuzione dell'analisi: {error}",
        "en": "Error executing analysis: {error}",
        "es": "Error al ejecutar el análisis: {error}",
        "fr": "Erreur lors de l'exécution de l'analyse : {error}",
        "de": "Fehler bei der Ausführung der Analyse: {error}",
    },
    "analysis_fallback": {
        "pt": "Análise concluída com {count} registro(s) retornado(s).",
        "it": "Analisi completata con {count} record restituiti.",
        "en": "Analysis completed with {count} record(s) returned.",
        "es": "Análisis completado con {count} registro(s) devuelto(s).",
        "fr": "Analyse terminée avec {count} enregistrement(s) renvoyé(s).",
        "de": "Analyse mit {count} zurückgegebenen Datensätzen abgeschlossen.",
    },
    "timeout_error": {
        "pt": "A análise excedeu o limite de segurança de {seconds} segundos.",
        "it": "L'analisi ha superato il limite di sicurezza di {seconds} secondi.",
        "en": "The analysis exceeded the safety timeout of {seconds} seconds.",
        "es": "El análisis superó el límite de seguridad de {seconds} segundos.",
        "fr": "L'analyse a dépassé le délai de sécurité de {seconds} secondes.",
        "de": "Die Analyse hat das Zeitlimit von {seconds} Sekunden überschritten.",
    },
    "generic_error": {
        "pt": "Encontrei um erro ao processar sua solicitação.",
        "it": "Si è verificato un errore durante l'elaborazione della richiesta.",
        "en": "I encountered an error while processing your request.",
        "es": "Encontré un error al procesar tu solicitud.",
        "fr": "Une erreur est survenue lors du traitement de votre demande.",
        "de": "Bei der Verarbeitung Ihrer Anfrage ist ein Fehler aufgetreten.",
    },
    "chart_map_error": {
        "pt": "Não foi possível mapear as colunas para o gráfico.",
        "it": "Impossibile mappare le colonne per il grafico.",
        "en": "Could not map the columns to the chart.",
        "es": "No se pudieron asignar las columnas al gráfico.",
        "fr": "Impossible de mapper les colonnes au graphique.",
        "de": "Die Spalten konnten dem Diagramm nicht zugeordnet werden.",
    },
    "chart_cols_missing": {
        "pt": "As colunas selecionadas para o gráfico não existem no resultado.",
        "it": "Le colonne selezionate per il grafico non esistono nei risultati.",
        "en": "The selected columns for the chart do not exist in the result.",
        "es": "Las columnas seleccionadas para el gráfico no existen en el resultado.",
        "fr": "Les colonnes sélectionnées pour le graphique n'existent pas dans le résultat.",
        "de": "Die ausgewählten Spalten für das Diagramm sind im Ergebnis nicht vorhanden.",
    },
    "no_report_yet": {
        "pt": "Nenhuma análise foi realizada ainda para gerar o relatório executivo.",
        "it": "Nessuna analisi è stata ancora eseguita per generare il report esecutivo.",
        "en": "No analysis has been performed yet to generate an executive report.",
        "es": "Aún no se ha realizado ningún análisis para generar el informe ejecutivo.",
        "fr": "Aucune analyse n'a encore été effectuée pour générer le rapport exécutif.",
        "de": "Es wurde noch keine Analyse durchgeführt, um einen Bericht zu erstellen.",
    },
    "unanswerable_response": {
        "pt": "Não é possível responder com os dados disponíveis: {reason}",
        "it": "Non è possibile rispondere con i dati disponibili: {reason}",
        "en": "Cannot answer with the available dataset columns: {reason}",
        "es": "No es posible responder con los datos disponibles: {reason}",
        "fr": "Impossible de répondre avec les données disponibles : {reason}",
        "de": "Mit den vorhandenen Datensatzspalten nicht beantwortbar: {reason}",
    },
    "general_system": {
        "pt": "Você é um assistente geral prestativo do sistema de IA 'The Council'. Responda de forma concisa EXCLUSIVAMENTE em Português (PT-BR).",
        "it": "Sei un assistente generale utile del sistema AI 'The Council'. Rispondi in modo conciso ESCLUSIVAMENTE in Italiano.",
        "en": "You are a helpful general assistant for 'The Council' AI system. Reply concisely EXCLUSIVELY in English.",
        "es": "Eres un asistente general útil del sistema de IA 'The Council'. Responde de forma concisa EXCLUSIVAMENTE en Español.",
        "fr": "Vous êtes un assistant général utile du système d'IA 'The Council'. Répondez de manière concise EXCLUSIVEMENT en Français.",
        "de": "Sie sind ein hilfreicher Assistent des KI-Systems 'The Council'. Antworten Sie prägnant AUSSCHLIESSLICH auf Deutsch.",
    },
    "librarian_system": {
        "pt": "Você é o Agente Bibliotecário. Responda EXCLUSIVAMENTE em Português (PT-BR) baseando-se APENAS no contexto fornecido. Se não estiver no contexto, informe isso.",
        "it": "Sei l'Agente Bibliotecario. Rispondi ESCLUSIVAMENTE in Italiano basandoti SOLO sul contesto fornito. Se l'informazione non è nel contesto, segnalalo.",
        "en": "You are the Librarian Agent. Answer EXCLUSIVELY in English based ONLY on the provided context. If the answer is missing, state so.",
        "es": "Eres el Agente Bibliotecario. Responde EXCLUSIVAMENTE en Español basándote SOLO en el contexto proporcionado. Si no está, indícalo.",
        "fr": "Vous êtes l'Agent Bibliothécaire. Répondez EXCLUSIVEMENT en Français en vous basant UNIQUEMENT sur le contexte fourni.",
        "de": "Sie sind der Bibliothekar-Agent. Antworten Sie AUSSCHLIESSLICH auf Deutsch und nur basierend auf dem bereitgestellten Kontext.",
    },
    "librarian_empty": {
        "pt": "LIBRARIAN_RESPONSE:\nNenhum documento relevante encontrado nos arquivos.",
        "it": "LIBRARIAN_RESPONSE:\nNessun documento pertinente trovato negli archivi.",
        "en": "LIBRARIAN_RESPONSE:\nNo relevant documents found in the archives.",
        "es": "LIBRARIAN_RESPONSE:\nNo se encontraron documentos relevantes en los archivos.",
        "fr": "LIBRARIAN_RESPONSE:\nAucun document pertinent trouvé dans les archives.",
        "de": "LIBRARIAN_RESPONSE:\nKeine relevanten Dokumente im Archiv gefunden.",
    },
    "reporting_instruction": {
        "pt": (
            "Você é um Consultor de Dados Sênior. Crie um Relatório Executivo conciso EXCLUSIVAMENTE em Português (PT-BR), "
            "baseado APENAS nos achados abaixo, mesmo que nomes de colunas estejam em inglês.\n"
            "Formato:\n## Relatório Executivo\n[Resumo]\n\n### Principais Insights\n- [Insight 1]\n- [Insight 2]\n- [Insight 3]\n\n### Próximos Passos\n- [Ação sugerida]"
        ),
        "it": (
            "Sei un Consulente Dati Senior. Redigi un Report Esecutivo sintetico ESCLUSIVAMENTE in Italiano, "
            "basato SOLO sui risultati verificati qui sotto, anche se i nomi delle colonne sono in inglese.\n"
            "Formato:\n## Report Esecutivo\n[Sintesi]\n\n### Principali Evidenze\n- [Evidenza 1]\n- [Evidenza 2]\n- [Evidenza 3]\n\n### Prossimi Passi\n- [Azione consigliata]"
        ),
        "en": (
            "You are a Senior Data Consultant. Write a concise Executive Report EXCLUSIVELY in English, "
            "based ONLY on the verified findings below.\n"
            "Format:\n## Executive Report\n[Summary]\n\n### Key Insights\n- [Insight 1]\n- [Insight 2]\n- [Insight 3]\n\n### Next Steps\n- [Recommended action]"
        ),
        "es": (
            "Eres un Consultor de Datos Sénior. Redacta un Informe Ejecutivo conciso EXCLUSIVAMENTE en Español, "
            "basado SOLO en los hallazgos verificados a continuación.\n"
            "Formato:\n## Informe Ejecutivo\n[Resumen]\n\n### Hallazgos Clave\n- [Hallazgo 1]\n- [Hallazgo 2]\n- [Hallazgo 3]\n\n### Próximos Pasos\n- [Acción recomendada]"
        ),
        "fr": (
            "Vous êtes Consultant Données Senior. Rédigez un Rapport Exécutif concis EXCLUSIVEMENT en Français, "
            "basé UNIQUEMENT sur les résultats vérifiés ci-dessous.\n"
            "Format:\n## Rapport Exécutif\n[Résumé]\n\n### Points Clés\n- [Point 1]\n- [Point 2]\n- [Point 3]\n\n### Prochaines Étapes\n- [Action recommandée]"
        ),
        "de": (
            "Sie sind Senior Data Consultant. Erstellen Sie einen prägnanten Executive Report AUSSCHLIESSLICH auf Deutsch, "
            "nur basierend auf den geprüften Ergebnissen unten.\n"
            "Format:\n## Executive Report\n[Zusammenfassung]\n\n### Wichtigste Erkenntnisse\n- [Erkenntnis 1]\n- [Erkenntnis 2]\n- [Erkenntnis 3]\n\n### Nächste Schritte\n- [Empfohlene Maßnahme]"
        ),
    },
}


def get_localized_text(language: str, key: str, **kwargs) -> str:
    lang: SupportedLanguage = language if language in _LANGUAGE_LABELS else "en"
    template = _LOCALIZED_MESSAGES.get(key, {}).get(lang) or _LOCALIZED_MESSAGES.get(key, {}).get("en", "")
    return template.format(**kwargs) if kwargs else template
