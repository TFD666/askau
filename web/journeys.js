/* AskAU guided journeys (Point 4). Configuration only: journeys guide the user to a question; the answer always
   comes from /v1/chat (retrieval, citations, guards). No rates, eligibility rules or procedures belong here.
   Every text field is {en, hi, hinglish}; a missing language falls back to English.
   Option: {label, value?, next?: stepId, ask?: template}. Templates may use {stepId} = value chosen at that step. */
window.ASKAU_JOURNEYS = {
  version: "2026-12-20.1",
  journeys: [
    {
      id: "open-account", icon: "🏦",
      title: { en: "Open a bank account", hi: "बैंक खाता खोलें", hinglish: "Bank account kholna" },
      desc: { en: "Eligibility, documents, account types, how to apply", hi: "पात्रता, दस्तावेज़, खाते के प्रकार, आवेदन", hinglish: "Eligibility, documents, account types, apply kaise karein" },
      steps: [
        { id: "type",
          prompt: { en: "Which account are you interested in?", hi: "आप किस खाते के बारे में जानना चाहते हैं?", hinglish: "Aap kaunse account ke baare mein jaanna chahte hain?" },
          options: [
            { label: { en: "Savings account", hi: "बचत खाता", hinglish: "Savings account" }, value: { en: "savings account", hi: "बचत खाता", hinglish: "savings account" }, next: "topic" },
            { label: { en: "Current account", hi: "चालू खाता", hinglish: "Current account" }, value: { en: "current account", hi: "चालू खाता", hinglish: "current account" }, next: "topic" },
            { label: { en: "NRI account", hi: "NRI खाता", hinglish: "NRI account" }, value: { en: "NRI account", hi: "NRI खाता", hinglish: "NRI account" }, next: "topic" }
          ] },
        { id: "topic",
          prompt: { en: "What would you like to know?", hi: "आप क्या जानना चाहते हैं?", hinglish: "Aap kya jaanna chahte hain?" },
          options: [
            { label: { en: "Who can open it", hi: "कौन खोल सकता है", hinglish: "Kaun khol sakta hai" },
              ask: { en: "Who is eligible to open a {type} with AU Small Finance Bank?", hi: "AU Small Finance Bank में {type} खोलने के लिए कौन पात्र है?", hinglish: "AU Small Finance Bank mein {type} kholne ke liye eligibility kya hai?" } },
            { label: { en: "Documents needed", hi: "ज़रूरी दस्तावेज़", hinglish: "Documents" },
              ask: { en: "What documents are needed to open a {type} with AU Small Finance Bank?", hi: "AU Small Finance Bank में {type} खोलने के लिए कौन से दस्तावेज़ चाहिए?", hinglish: "AU Small Finance Bank mein {type} kholne ke liye kaunse documents chahiye?" } },
            { label: { en: "Types and features", hi: "प्रकार और विशेषताएँ", hinglish: "Types aur features" },
              ask: { en: "What {type} options does AU Small Finance Bank offer and what are their features?", hi: "AU Small Finance Bank कौन से {type} विकल्प देता है और उनकी विशेषताएँ क्या हैं?", hinglish: "AU Small Finance Bank kaunse {type} options deta hai aur unke features kya hain?" } },
            { label: { en: "How to apply", hi: "आवेदन कैसे करें", hinglish: "Apply kaise karein" },
              ask: { en: "How do I open a {type} with AU Small Finance Bank?", hi: "AU Small Finance Bank में {type} कैसे खोलें?", hinglish: "AU Small Finance Bank mein {type} kaise kholein?" } }
          ] }
      ]
    },
    {
      id: "fixed-deposits", icon: "📈",
      title: { en: "Explore fixed deposits", hi: "फिक्स्ड डिपॉज़िट जानें", hinglish: "Fixed deposit samjhein" },
      desc: { en: "Rates, tenures, eligibility, premature withdrawal", hi: "ब्याज दर, अवधि, पात्रता, समय से पहले निकासी", hinglish: "Rates, tenure, eligibility, premature withdrawal" },
      steps: [
        { id: "who",
          prompt: { en: "Who is the deposit for?", hi: "जमा किसके लिए है?", hinglish: "Deposit kiske liye hai?" },
          options: [
            { label: { en: "Regular customer", hi: "सामान्य ग्राहक", hinglish: "Regular customer" }, value: { en: "fixed deposit", hi: "फिक्स्ड डिपॉज़िट (FD)", hinglish: "fixed deposit (FD)" }, next: "topic" },
            { label: { en: "Senior citizen", hi: "वरिष्ठ नागरिक", hinglish: "Senior citizen" }, value: { en: "fixed deposit for senior citizens", hi: "वरिष्ठ नागरिकों की FD", hinglish: "senior citizen FD" }, next: "topic" },
            { label: { en: "NRI", hi: "NRI", hinglish: "NRI" }, value: { en: "NRI fixed deposit", hi: "NRI FD", hinglish: "NRI FD" }, next: "topic" }
          ] },
        { id: "topic",
          prompt: { en: "What would you like to know?", hi: "आप क्या जानना चाहते हैं?", hinglish: "Aap kya jaanna chahte hain?" },
          options: [
            { label: { en: "Interest rates", hi: "ब्याज दरें", hinglish: "Interest rates" },
              ask: { en: "What are the interest rates for a {who} at AU Small Finance Bank?", hi: "AU Small Finance Bank में {who} की ब्याज दरें क्या हैं?", hinglish: "AU Small Finance Bank mein {who} ki interest rates kya hain?" } },
            { label: { en: "Tenures", hi: "अवधि", hinglish: "Tenure" },
              ask: { en: "What tenures are available for a {who} at AU Small Finance Bank?", hi: "AU Small Finance Bank में {who} के लिए कौन सी अवधि उपलब्ध है?", hinglish: "AU Small Finance Bank mein {who} ke liye kaunse tenure available hain?" } },
            { label: { en: "Eligibility", hi: "पात्रता", hinglish: "Eligibility" },
              ask: { en: "Who is eligible for a {who} at AU Small Finance Bank?", hi: "AU Small Finance Bank में {who} के लिए कौन पात्र है?", hinglish: "AU Small Finance Bank mein {who} ke liye eligibility kya hai?" } },
            { label: { en: "Premature withdrawal", hi: "समय से पहले निकासी", hinglish: "Premature withdrawal" },
              ask: { en: "What are the rules and charges for premature withdrawal of a {who} at AU Small Finance Bank?", hi: "AU Small Finance Bank में {who} समय से पहले तोड़ने के नियम और शुल्क क्या हैं?", hinglish: "AU Small Finance Bank mein {who} premature withdrawal ke rules aur charges kya hain?" } }
          ] }
      ]
    },
    {
      id: "loans", icon: "🏠",
      title: { en: "Understand a loan", hi: "लोन को समझें", hinglish: "Loan samjhein" },
      desc: { en: "Loan types, eligibility, documents, how to apply", hi: "लोन के प्रकार, पात्रता, दस्तावेज़, आवेदन", hinglish: "Loan types, eligibility, documents, apply kaise karein" },
      steps: [
        { id: "type",
          prompt: { en: "Which loan are you looking at?", hi: "आप कौन सा लोन देख रहे हैं?", hinglish: "Aap kaunsa loan dekh rahe hain?" },
          options: [
            { label: { en: "Home loan", hi: "होम लोन", hinglish: "Home loan" }, value: { en: "home loan", hi: "होम लोन", hinglish: "home loan" }, next: "topic" },
            { label: { en: "Vehicle loan", hi: "वाहन लोन", hinglish: "Vehicle loan" }, value: { en: "vehicle loan", hi: "वाहन लोन", hinglish: "vehicle loan" }, next: "topic" },
            { label: { en: "Gold loan", hi: "गोल्ड लोन", hinglish: "Gold loan" }, value: { en: "gold loan", hi: "गोल्ड लोन", hinglish: "gold loan" }, next: "topic" },
            { label: { en: "Business loan", hi: "बिज़नेस लोन", hinglish: "Business loan" }, value: { en: "business loan", hi: "बिज़नेस लोन", hinglish: "business loan" }, next: "topic" },
            { label: { en: "Show all loan types", hi: "सभी लोन देखें", hinglish: "Saare loan types" },
              ask: { en: "What types of loans does AU Small Finance Bank offer?", hi: "AU Small Finance Bank कौन-कौन से लोन देता है?", hinglish: "AU Small Finance Bank kaunse loans deta hai?" } }
          ] },
        { id: "topic",
          prompt: { en: "What would you like to know?", hi: "आप क्या जानना चाहते हैं?", hinglish: "Aap kya jaanna chahte hain?" },
          options: [
            { label: { en: "Eligibility", hi: "पात्रता", hinglish: "Eligibility" },
              ask: { en: "What is the eligibility for a {type} from AU Small Finance Bank?", hi: "AU Small Finance Bank से {type} के लिए पात्रता क्या है?", hinglish: "AU Small Finance Bank se {type} ke liye eligibility kya hai?" } },
            { label: { en: "Documents needed", hi: "ज़रूरी दस्तावेज़", hinglish: "Documents" },
              ask: { en: "What documents are required for a {type} from AU Small Finance Bank?", hi: "AU Small Finance Bank से {type} के लिए कौन से दस्तावेज़ चाहिए?", hinglish: "AU Small Finance Bank se {type} ke liye kaunse documents chahiye?" } },
            { label: { en: "How to apply", hi: "आवेदन कैसे करें", hinglish: "Apply kaise karein" },
              ask: { en: "How do I apply for a {type} with AU Small Finance Bank?", hi: "AU Small Finance Bank में {type} के लिए आवेदन कैसे करें?", hinglish: "AU Small Finance Bank mein {type} ke liye apply kaise karein?" } }
          ] }
      ]
    },
    {
      id: "banking-help", icon: "🛟",
      title: { en: "Get help with a banking process", hi: "बैंकिंग प्रक्रिया में मदद", hinglish: "Banking process mein help" },
      desc: { en: "KYC, account opening help, cards, where to get support", hi: "KYC, खाता खोलने में मदद, कार्ड, सहायता कहाँ मिले", hinglish: "KYC, account opening help, cards, support kahan milega" },
      steps: [
        { id: "need",
          prompt: { en: "What do you need help with?", hi: "आपको किसमें मदद चाहिए?", hinglish: "Aapko kis cheez mein help chahiye?" },
          options: [
            { label: { en: "KYC", hi: "KYC", hinglish: "KYC" },
              ask: { en: "How can I update or complete my KYC with AU Small Finance Bank?", hi: "AU Small Finance Bank में अपना KYC कैसे अपडेट या पूरा करें?", hinglish: "AU Small Finance Bank mein apna KYC kaise update ya complete karein?" } },
            { label: { en: "Help opening an account", hi: "खाता खोलने में मदद", hinglish: "Account kholne mein help" },
              ask: { en: "Where can I get help with opening an account at AU Small Finance Bank?", hi: "AU Small Finance Bank में खाता खोलने में मदद कहाँ मिलेगी?", hinglish: "AU Small Finance Bank mein account kholne mein help kahan milegi?" } },
            { label: { en: "Cards", hi: "कार्ड", hinglish: "Cards" }, next: "card" },
            { label: { en: "Contact or complaint", hi: "संपर्क या शिकायत", hinglish: "Contact ya complaint" },
              ask: { en: "How can I contact AU Small Finance Bank customer care or raise a complaint?", hi: "AU Small Finance Bank कस्टमर केयर से कैसे संपर्क करें या शिकायत कैसे दर्ज करें?", hinglish: "AU Small Finance Bank customer care se kaise contact karein ya complaint kaise karein?" } }
          ] },
        { id: "card",
          prompt: { en: "What about your card?", hi: "कार्ड के बारे में क्या जानना है?", hinglish: "Card ke baare mein kya jaanna hai?" },
          options: [
            { label: { en: "Lost or stolen card", hi: "कार्ड खो गया या चोरी हुआ", hinglish: "Card kho gaya / chori" },
              ask: { en: "What should I do if my AU debit or credit card is lost or stolen?", hi: "AU डेबिट या क्रेडिट कार्ड खो जाए या चोरी हो जाए तो क्या करें?", hinglish: "AU debit ya credit card kho jaye ya chori ho jaye to kya karein?" } },
            { label: { en: "Card fees and charges", hi: "कार्ड शुल्क", hinglish: "Card fees aur charges" },
              ask: { en: "What are the fees and charges for AU debit and credit cards?", hi: "AU डेबिट और क्रेडिट कार्ड के शुल्क क्या हैं?", hinglish: "AU debit aur credit card ke fees aur charges kya hain?" } },
            { label: { en: "Card types", hi: "कार्ड के प्रकार", hinglish: "Card types" },
              ask: { en: "What credit and debit cards does AU Small Finance Bank offer?", hi: "AU Small Finance Bank कौन से क्रेडिट और डेबिट कार्ड देता है?", hinglish: "AU Small Finance Bank kaunse credit aur debit cards deta hai?" } }
          ] }
      ]
    }
  ]
};
