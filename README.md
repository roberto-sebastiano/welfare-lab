# welfare-lab

Un servizio serverless su AWS, scritto con CDK in Python, costruito attorno a tre domande da piattaforma:

1. **Come rilascio in sicurezza?** Un ambiente completo per ogni pull request, deploy in produzione solo da `main` con approvazione, nessuna chiave AWS su GitHub.
2. **Come so che funziona?** Log, metriche e tracce standard su ogni Lambda, uno SLO di disponibilità con allarmi sul burn rate, una dashboard.
3. **Cosa succede quando qualcosa si ripete o fallisce?** Eventi asincroni con DLQ e un consumer idempotente.

## Architettura

```
Client ─▶ API Gateway (REST) ─▶ Lambda Handler ─▶ DynamoDB (Transactions)
                                      │
                                      └─▶ EventBridge (bus) ─regola─▶ SQS ─▶ Lambda Consumer ─▶ DynamoDB (idempotenza)
                                                                       │
                                                                       └─▶ DLQ (dopo 3 tentativi)
```

## Cosa c'è dentro

**Golden path per le Lambda.** Ogni funzione nasce da `observed_function()`, con log group e retention (7 giorni fuori produzione, 30 in produzione), Powertools per log strutturati, metriche e tracce, X-Ray attivo e variabili standard. Chi aggiunge una Lambda sceglie solo handler e variabili: l'osservabilità arriva gratis.

**Eventi e idempotenza.** L'API salva la transazione e pubblica un evento `TransactionCreated` su EventBridge. Una regola lo porta in una coda SQS, letta dal consumer con batch parziale (`ReportBatchItemFailures`): si ritentano solo i messaggi falliti. Il consumer è idempotente sulla chiave della transazione (Powertools Idempotency, su una tabella DynamoDB con TTL). Dopo 3 tentativi il messaggio finisce nella DLQ.

**SLO e allarmi.** SLO di disponibilità del 99,9% sulle richieste dell'API (risposte non 5xx). Allarmi sul burn rate dell'error budget, a finestre multiple:
- **page:** burn rate 14,4× su 1 ora **e** su 5 minuti;
- **ticket:** burn rate 6× su 6 ore **e** su 30 minuti.

In più, allarmi sul flusso asincrono (DLQ non vuota, messaggio più vecchio in coda oltre 5 minuti) e sulla latenza p99 dell'API. Gli allarmi notificano un topic SNS; l'email è collegata solo in produzione.

Una scelta da dichiarare: nel workbook SRE di Google anche il 6× su 6 ore è un page. Qui è un ticket perché il servizio non ha reperibilità notturna; con un team in reperibilità lo porterei a page.

**Dashboard.** Disponibilità nel periodo, stato degli allarmi, richieste e 5xx, latenza p50/p99, burn rate con le soglie, coda e DLQ, transazioni create e transazioni elaborate.

**Ambienti.** Lo stesso stack con `-c stage=…`:

| Stage | Quando | Dati |
|---|---|---|
| `dev` | a mano | eliminati con lo stack |
| `pr-<numero>` | a ogni pull request | eliminati alla chiusura della PR |
| `prod` | push su `main`, con approvazione | `RETAIN` e deletion protection sulle tabelle |

## CI/CD con GitHub Actions e OIDC

| Workflow | Cosa fa |
|---|---|
| `pr.yml` | a ogni push sulla PR: `cdk diff`, deploy dell'ambiente `pr-<numero>`, smoke test sull'URL, commento sulla PR con URL e diff |
| `pr-cleanup.yml` | alla chiusura della PR: `cdk destroy` dell'ambiente |
| `main.yml` | push su `main`: deploy di `prod` dentro il GitHub Environment `prod`, con approvazione |

**Nessuna chiave AWS su GitHub.** I workflow ottengono credenziali temporanee con OIDC. Il ruolo `welfare-lab-github-deploy` (stack `WelfareLab-GithubOidc`) si fida **solo** di questo repository e solo di due casi: job di una pull request e job nell'environment `prod`. Il `sub` usa il formato con gli ID immutabili del proprietario e del repository. L'unico permesso del ruolo è assumere i ruoli creati da `cdk bootstrap`.

Le PR aperte da un fork non ricevono il token OIDC, quindi non possono fare deploy. Ogni ambiente ha un gruppo di `concurrency` che non interrompe mai un deploy a metà.

## Comandi

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

pytest -q                        # test del template
cdk deploy WelfareLab-dev        # ambiente di sviluppo
cdk deploy WelfareLab-GithubOidc # una volta per account: provider OIDC e ruolo per GitHub

URL=$(aws cloudformation describe-stacks --stack-name WelfareLab-dev --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
curl "$URL"              # crea una transazione
curl "$URL?fail=1"       # errore simulato: consuma l'error budget
curl "$URL?poison=1"     # evento non elaborabile: finisce in DLQ dopo 3 tentativi

cdk destroy WelfareLab-dev
```

## Test

`tests/unit` controlla con le assertion di CDK le proprietà che non devono cambiare per sbaglio: coda con DLQ e 3 tentativi, batch parziale sul consumer, tracing su tutte le Lambda, i due allarmi compositi dello SLO, e le tabelle che in produzione restano (`RETAIN` e deletion protection) mentre negli altri ambienti si eliminano.
