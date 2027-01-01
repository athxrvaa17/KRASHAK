from __future__ import annotations


LANGUAGES = {"English": "en", "हिन्दी": "hi"}

TEXT = {
    "en": {
        "overview": "Overview",
        "farm_plan": "Farm plan",
        "crop_advisor": "Crop advisor",
        "mandi_prices": "Mandi prices",
        "arrival_predictor": "Mandi arrival predictor",
        "sell_store": "Sell vs store",
        "storage": "Warehouse & storage",
        "machinery": "Farm machinery",
        "finance": "Financial dashboard",
        "schemes": "Schemes & insurance",
        "settings": "Farm profile & settings",
        "welcome": "Your farm, market and money decisions in one place.",
        "profile_missing": "Add your farm profile to personalize planning.",
        "market_unavailable": "Market data is not available right now.",
        "weather_unavailable": "Weather service is not connected.",
        "prediction_unavailable": "No arrival-forecast model is configured. Observations are not predictions.",
        "no_activity": "Recent activity is not recorded in this prototype.",
    },
    "hi": {
        "overview": "मुख्य जानकारी",
        "farm_plan": "खेत की योजना",
        "crop_advisor": "फसल सलाह",
        "mandi_prices": "मंडी भाव",
        "arrival_predictor": "मंडी आवक पूर्वानुमान",
        "sell_store": "बेचें या भंडारण करें",
        "storage": "गोदाम और भंडारण",
        "machinery": "कृषि मशीनरी",
        "finance": "खेत का वित्त",
        "schemes": "योजनाएँ और बीमा",
        "settings": "खेत प्रोफ़ाइल और सेटिंग्स",
        "welcome": "खेत, मंडी और वित्त से जुड़े निर्णय एक जगह।",
        "profile_missing": "योजना को अपने खेत के अनुसार देखने के लिए प्रोफ़ाइल जोड़ें।",
        "market_unavailable": "अभी मंडी डेटा उपलब्ध नहीं है।",
        "weather_unavailable": "मौसम सेवा कनेक्ट नहीं है।",
        "prediction_unavailable": "आवक पूर्वानुमान मॉडल कॉन्फ़िगर नहीं है। अवलोकन पूर्वानुमान नहीं हैं।",
        "no_activity": "इस प्रोटोटाइप में हाल की गतिविधि दर्ज नहीं होती।",
    },
}


def tr(key: str, language: str = "en") -> str:
    return TEXT.get(language, TEXT["en"]).get(key, TEXT["en"].get(key, key))
