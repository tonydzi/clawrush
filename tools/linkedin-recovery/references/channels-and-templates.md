# Каналы эскалации и готовые шаблоны (`/linkedin-recovery`)

## 1. Живые vs закрытые двери LinkedIn и регуляторов

| Канал / адрес | Статус (проверено 26-29.11.2026) | Назначение |
|---|---|---|
| `dpo@linkedin.com` | **Мёртв** (автоответ «no longer active or monitored») | Не слать; использовать факт недоступности как улику по GDPR Art. 12(2) / 37(7) |
| `privacy@linkedin.com` | **Закрыт** (отправляет в веб-форму) | Только для фиксации факта автоответа |
| `lsssupport@linkedin.com` | **Закрыт для новых запросов** (`retired for all new requests`) | Старая поддержка Sales Navigator |
| `https://www.linkedin.com/help/linkedin/ask/TSO-DPO` | **Живой** (ручная reCAPTCHA, страна + подпись) | Запрос DPO LinkedIn Ireland по GDPR Art. 15, 16, 22(3) (запускает 30-дневный срок Art. 12(3)) |
| `legal@linkedin.com` (cc руководство / CEO) | **Живой** (отскока нет; пробил стену к Executive Escalations) | Досудебная претензия без капчи + требование ручной проверки |
| `buscond@microsoft.com` | **Автоквитанция** (оговорка: может не ответить на клиентские запросы) | Корпоративный комплаенс материнской компании |
| `info@dataprotection.ie` | **Живой** (Irish DPC регистрирует дела ст. 77 GDPR) | Надзорный орган контролёра LinkedIn Ireland ULC (срок первичной оценки ~20 раб. дней) |
| `dsc@anacom.pt` (или свой национальный DSC в ЕС) + cc `usersupport@cnam.ie` | **Живой** (Coimisiún na Meán выдаёт справочный номер; передача идёт через национальный DSC по ст. 53 DSA) | Жалоба координатору цифровых услуг по ст. 17/20/53 DSA |
| `https://www.user-rights.org/en/case-review` (`info@user-rights.org`) | **Живой** (LinkedIn прямо в охвате; бесплатно или недорого для пользователя, решение не обязательно для платформы; ~90 дней) | не измерено: проценты из открытых источников не проверены, наш кейс n=1 |
| `info@adroit.legal` | **Живой** (сертифицированный орган ст. 21 DSA, Мальта) | Альтернативный арбитраж по DSA Art. 21 |
| `consumer@dao.sccgov.org` | **Живой** (бесплатная медиация прокуратуры Санта-Клары) | Американская полоса по месту штаб-квартиры LinkedIn (Sunnyvale, CA) |
| `https://www.bbb.org/us/ca/sunnyvale/profile/social-media-marketing/linkedin-corporation-1216-239807/complaints` | **Живой** (7-10 раб. дней) | Подавать **после** истечения окна досудебной претензии и не смешивать в один день с заявкой ЕС |
| `@LinkedInHelp` (X / Twitter) | **Живой** | Публичный пинг **только с готовым номером свежего тикета** (`Case #...`) и без рекламных хвостов |
| Юристы ЕС (`LG Köln 28 O 425/25`, `KG Berlin 10 W 85/22`) | Прецеденты принудительного возврата аккаунта | не измерено: проценты из открытых источников не проверены, наш кейс n=1 |

> Осторожно (ловушка): **Appeals Centre Europe** LinkedIn **НЕ покрывает** (подтверждено их официальным FAQ).

---

## 2. Готовые 7-bit ASCII шаблоны («Бери и вставляй»)

Перед отправкой замени все плейсхолдеры `<...>` и убедись, что в тексте нет ни одного символа с кодом `> U+FFFF`.

### Шаблон A. Веб-форма `TSO-DPO` или поддержка (живая сверка имени с паспортом)
```text
Subject: Request for Human Identity Review and Name Record Check (<YOUR_PROFILE_SLUG>)

Hello LinkedIn Support and Privacy Team,

I am requesting human review and an official identity verification route to restore access to my restricted LinkedIn profile (NOT account closure or data deletion):
- Profile URL: <YOUR_PROFILE_URL>
- Verified contact email: <YOUR_ACCOUNT_EMAIL>
- Legal name on government ID: <YOUR_LEGAL_PASSPORT_NAME>

Facts from prior correspondence:
1. Prior LinkedIn support replies cited inaccurate profile information or identity discrepancy (prior reference numbers: <PRIOR_CASE_IDS_OR_ON_REQUEST>).
2. <YOUR_VERIFIED_EVIDENCE_FACT: e.g. Stylized Unicode characters in email header or exact mismatch observed in prior replies>

Specific request:
1. Under GDPR Articles 15, 16, and 22(3) (or CCPA Section 1798.106 for US residents), please have a human specialist verify my profile name record in plain Latin ASCII matching my government ID (<YOUR_LEGAL_PASSPORT_NAME>) and disclose the exact restriction basis.
2. Please provide LinkedIn's official human-reviewed identity verification link so I can verify my identity and restore access to my existing profile and connections.

Thank you,
<YOUR_LEGAL_PASSPORT_NAME>
Reply email: <YOUR_ACCOUNT_EMAIL>
```

### Шаблон B. Ответ на шаблонный отказ бота / Executive Escalations («метод 7-го тикета»)
```text
Hello LinkedIn Trust & Safety / Executive Escalations Team,

Thank you for opening Case <FRESH_CASE_ID>. However, the response still does not identify the specific policy clause allegedly violated and appears to rely on automated template text.

Because my restriction involves an identity/name-record check between <YOUR_VERIFIED_EVIDENCE_FACT> and the plain ASCII Latin spelling on my official passport (<YOUR_LEGAL_PASSPORT_NAME>), automated matching cannot resolve this without human intervention.

Pursuant to GDPR Article 22(3) (right to human review), Article 16 (rectification), and DSA Article 17/20 (statement of specific reasons), please:
1. State the exact policy violation recorded on <YOUR_PROFILE_URL>.
2. Assign a human Trust & Safety specialist to review my passport and restore profile access (NOT deletion or account closure).

Thank you,
<YOUR_LEGAL_PASSPORT_NAME>
Profile: <YOUR_PROFILE_URL>
Contact email: <YOUR_ACCOUNT_EMAIL>
```

### Шаблон C. Внесудебный спор ЕС `User Rights GmbH` (ст. 21 DSA, бесплатно или недорого для пользователя, решение не обязательно для платформы)
```text
Platform: LinkedIn (LinkedIn Ireland Unlimited Company)
Account URL: <YOUR_PROFILE_URL>
Recent Platform Decision / Case ID (within 12 months): <FRESH_CASE_ID> (<FRESH_DECISION_DATE>)
Measure contested: Account restriction / refusal to reinstate without specific statement of reasons or effective human identity review.

Summary of facts for Article 21 DSA review:
1. I am a resident in the European Union (<EU_COUNTRY>) and the rightful holder of <YOUR_PROFILE_URL> (<CONNECTIONS_COUNT> connections, paid history: <SUBSCRIPTION_DETAILS>).
2. LinkedIn restricted my profile citing inaccurate profile information / identity discrepancy. <YOUR_VERIFIED_EVIDENCE_FACT>.
3. On <FRESH_DECISION_DATE> under Case <FRESH_CASE_ID>, LinkedIn issued a generic refusal without naming a specific violation or resolving the human identity verification request under Articles 17 and 20 DSA.

Requested outcome: Restoration of access to <YOUR_PROFILE_URL> upon human verification of my government ID (<YOUR_LEGAL_PASSPORT_NAME>) and correction of the stored name field to plain ASCII Latin characters.
```

### Шаблон D. Публичный пинг `@LinkedInHelp` в X (только при наличии свежего `Case #`)
```text
@LinkedInHelp Hi team, could a human specialist please review Case #<FRESH_CASE_ID>? Automated checks have repeatedly failed against my plain-Latin government ID (<YOUR_VERIFIED_EVIDENCE_FACT>). Looking for a manual identity check to restore my account.
```

### Шаблон E. `BBB Silicon Valley` (США, только по истечении 10 рабочих дней досудебной претензии)
```text
Consumer: <YOUR_LEGAL_PASSPORT_NAME>, <YOUR_US_ADDRESS>
Account Access & Data Correction Complaint (NOT a deletion request) for <YOUR_PROFILE_URL> (contact email: <YOUR_ACCOUNT_EMAIL>):

I was a paying LinkedIn subscriber (<SUBSCRIPTION_DETAILS>) with approximately <CONNECTIONS_COUNT> professional connections. LinkedIn restricted my profile citing inaccurate profile information / identity discrepancy. <YOUR_VERIFIED_EVIDENCE_FACT>.

Published support/privacy email channels returned unmonitored/retired auto-replies, and a pre-litigation notice sent on <NOTICE_DATE> expired after 10 business days without restoration.

Desired settlement: Please assign a human specialist to reset my stored profile name record to plain ASCII matching my government ID (<YOUR_LEGAL_PASSPORT_NAME>), provide a human-reviewed ID verification link, and unlock <YOUR_PROFILE_URL> with all connections and messages intact.
```
