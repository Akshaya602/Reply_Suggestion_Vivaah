def display_analysis_results(analysis):
    """
    Displays the analysis results in a structured, numbered format.
    """
    print("\n" + "="*25 + " ANALYSIS " + "="*25)
    print(f"1. Keyphrase Extractions: {analysis.get('key_phrases', 'N/A')}")
    sentiment_label = analysis.get('sentiment_label', 'N/A').capitalize()
    sentiment_score = analysis.get('sentiment_score', 0)
    print(f"2. Sentiment Analysis: {sentiment_label} (Score: {sentiment_score:.2f})")

    print(f"3. Intent: {analysis.get('intent_detected', 'N/A').capitalize()}")

    print(f"4. Emotion: {analysis.get('emotion_detected', 'N/A').capitalize()}")

    print(f"5. Topic Extraction: {analysis.get('topics_detected', 'N/A')}")

    relevance_score = analysis.get('relevance_score', 0)
    print(f"6. Relevance Score: {relevance_score:.2f}")

    engagement_score = analysis.get('engagement_score', 0)
    engagement_level = analysis.get('engagement_level', 'N/A').capitalize()
    print(f"7. Engagement Score & Level: {engagement_level} (Score: {engagement_score:.2f})")

    reply_source = analysis.get('reply_source', 'N/A').upper()
    print(f"8. Reply Suggestion Source: {reply_source}")

    print("="*60)
