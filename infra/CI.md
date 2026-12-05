# Pipeline de infra (CI/CD)

Três workflows em `.github/workflows/` cuidam da infra. O `backend.yml` (testes e lint do backend) é outro assunto e não é descrito aqui.

| Workflow | Quando roda | Identidade no GCP | O que faz |
|---|---|---|---|
| `infra-plan.yml` | PR que mexe em `infra/` (menos `bootstrap/` e `dominio/`), `backend/` ou `frontend/` | `github-planner` (só lê) | `fmt -check`, `init`, `validate`, `plan`, e publica o plan num comentário do PR |
| `codeql.yml` | PR e push na `master` | nenhuma | análise estática de Python e JavaScript/TypeScript |
| `deploy-hml.yml` | push na `master` e disparo manual | `github-deployer` (escreve) | build das imagens, `apply` em `infra/`, job `migrate`, smoke test |

O GCP é acessado por Workload Identity Federation: cada job recebe um token OIDC de curta duração e o Google troca esse token pelas credenciais da service account. Não existe chave JSON em lugar nenhum. A explicação das duas identidades está em `infra/bootstrap/README.md`.

## Variáveis do repositório

Os workflows leem seis variáveis. Elas não são segredos (são nomes, e-mails e ids), então ficam como variáveis do repositório, não como secrets. Todas vêm do `infra/bootstrap`:

| Variável | De onde vem | Comando (dentro de `infra/bootstrap/`) |
|---|---|---|
| `GCP_PROJECT_ID` | saída `project_id` | `terraform output -raw project_id` |
| `GCP_REGION` | variável de entrada `region` do bootstrap (não é saída), a mesma do `terraform.tfvars`. Hoje `us-central1` | ler o `terraform.tfvars` |
| `GCP_WIF_PROVIDER` | saída `workload_identity_provider` | `terraform output -raw workload_identity_provider` |
| `GCP_PLANNER_SA` | saída `planner_service_account` | `terraform output -raw planner_service_account` |
| `GCP_DEPLOYER_SA` | saída `deployer_service_account` | `terraform output -raw deployer_service_account` |
| `TF_STATE_BUCKET` | saída `tfstate_bucket` | `terraform output -raw tfstate_bucket` |

Quem cadastra é o dono do repositório (@euvhmac), porque só ele roda o bootstrap e tem permissão de administrador no GitHub. O caminho na interface é Settings > Secrets and variables > Actions > aba Variables > New repository variable. Pela linha de comando, com o `gh` logado como dono:

```bash
gh variable set GCP_PROJECT_ID --body "$(terraform output -raw project_id)"
```

Repita o padrão para as outras cinco, trocando nome e saída.

Enquanto `GCP_WIF_PROVIDER` não existir, o job de plan do `infra-plan.yml` é pulado (aparece como `skipped`), para os PRs não ficarem vermelhos antes do bootstrap. O `deploy-hml.yml` faz o contrário: confere as seis variáveis no primeiro passo e falha com uma mensagem dizendo qual está faltando.

## Antes do primeiro deploy

1. A proteção da `master` precisa estar ligada. Quem faz merge na `master` muda a infra, porque o `github-deployer` só aceita tokens dessa branch e tem papéis de administração (IAM do projeto, service accounts, Compute Engine, Cloud Storage, Cloud Run). Sem proteção, qualquer commit na `master` roda com poder de dono. Em Settings > Branches, a regra para `master` precisa de: pull request obrigatório com aprovação do outro dono, push direto e `--force` bloqueados, e a regra valendo também para administradores.
2. O bootstrap precisa estar aplicado e as seis variáveis cadastradas, como na seção acima.
3. O repositório `chatbot` do Artifact Registry precisa existir. O deploy faz `docker push` antes do `terraform apply`, e o repositório `chatbot` é criado pelo próprio `infra/`. Num projeto novo ele ainda não existe, então o primeiro `push` falharia. O dono então aplica `infra/` uma vez na máquina dele, depois de revisar o `plan`, com as imagens padrão (`api_image` e `web_image` sem valor, que usam a imagem pública `hello`). Depois disso o pipeline assume.
4. A VM do banco precisa estar de pé. O primeiro `apply` local cria a VPC, o disco, a VM e o bucket de backup, e o Postgres leva de 1 a 3 minutos para responder depois disso (ver `infra/DB.md`). O pipeline roda o `migrate` logo depois do `apply`, então só deixe o deploy rodar quando o banco já estiver aceitando conexão.
5. O ambiente `hml` deve estar criado. O job de deploy declara `environment: hml`. O GitHub cria o ambiente na primeira execução, mas vale criá-lo antes em Settings > Environments e restringir os deployment branches à `master`.

## Como disparar um deploy manual

O deploy roda sozinho a cada push na `master`. Para rodar sem commit novo (por exemplo, depois de cadastrar uma variável que faltava):

- Pela interface: Actions > deploy-hml > Run workflow, com a branch `master` selecionada.
- Pela linha de comando: `gh workflow run deploy-hml.yml --ref master`.

Disparar a partir de outra branch falha de propósito no primeiro passo. A identidade `github-deployer` só aceita `refs/heads/master`, e a mensagem de erro do Google nesse caso é pouco clara.

Dois deploys nunca rodam juntos: o grupo de `concurrency` é `deploy-hml`, sem `cancel-in-progress`. Um deploy em andamento não é interrompido (cancelar um `apply` no meio é pior que esperar). Se chegarem vários pushes seguidos, o GitHub mantém só o mais recente na fila e descarta os pendentes mais antigos. Como cada deploy aplica o estado do commit dele, isso não perde nada.

## O que o deploy faz, em ordem

1. Confere que o ref é `refs/heads/master` e que as seis variáveis existem.
2. Entra no GCP como `github-deployer` e configura o Docker para o Artifact Registry.
3. Constrói e envia `<region>-docker.pkg.dev/<projeto>/chatbot/api:<sha do commit>`. A imagem `web` só é construída se existir `frontend/Dockerfile`. Sem ela, o Terraform recebe a imagem pública `us-docker.pkg.dev/cloudrun/container/hello`.
4. `terraform init` com o bucket das variáveis e prefixo `infra`, e `terraform apply -auto-approve` com as tags novas. As variáveis do Terraform entram por `TF_VAR_*` (e não por `-var`), então uma variável ainda não declarada em `infra/` é ignorada em vez de quebrar o `apply`.
5. Lê as saídas `api_service_url` e `migrate_job_name` e executa o job `migrate` com `--wait`. Se a migração falhar, o workflow fica vermelho.
6. Smoke test: `GET <api_service_url>/healthz`, até 5 tentativas, com espera de 5, 10, 20 e 40 segundos entre elas (o primeiro acesso pode pegar a instância fria).

Falha em qualquer passo deixa o workflow vermelho. Não há rollback automático: para voltar, reverta o commit por PR, e o merge dispara um novo deploy.

## Quando o deploy recria a VM do banco

Qualquer mudança em `infra/db/`, em `postgres_image_tag` ou em `db_external_ip` troca a VM (o `cloud-init` só roda no boot, ver `infra/DB.md`). Os dados ficam no disco separado e não se perdem, mas o banco fica fora do ar por 1 a 3 minutos. Se o deploy for o que causou a troca, o job `migrate` roda nessa janela e falha, e o workflow fica vermelho. Não é erro de migração: espere o banco subir e rode o workflow de novo (`gh workflow run deploy-hml.yml --ref master`). O comentário de plan no PR mostra a substituição (`must be replaced` em `google_compute_instance.db` e `terraform_data.db_config`), então dá para saber antes.

## Regra de compatibilidade das migrações

O `migrate` roda depois do `apply`. Por alguns segundos, a versão nova da API já está no ar e o schema do banco ainda é o antigo. Por isso, toda migração precisa ser compatível com a versão anterior do código:

- Coluna nova entra como nula (ou com valor padrão) num deploy, e o código só passa a depender dela no deploy seguinte.
- Remover ou renomear coluna, tabela ou índice que o código antigo usa acontece só num deploy posterior, depois que nenhuma versão no ar lê mais aquilo.
- Mudanças que exigem as duas coisas ao mesmo tempo (por exemplo, trocar o tipo de uma coluna) viram duas ou mais migrações, em deploys diferentes.

Esse é o padrão expand/contract. Quem revisa um PR com migração precisa conferir essa regra.

## O comentário de plan no PR

- O plan fica num único comentário, atualizado a cada push no PR. O workflow procura o comentário anterior pelo marcador `infra-plan-sticky-comment`, só entre os escritos pelo bot, e edita em vez de criar outro.
- O plan roda com `-lock=false`: o `github-planner` só lê o bucket do estado e não consegue criar o arquivo de lock. É seguro porque o plan não escreve estado.
- As tags das imagens usam o SHA do PR, então todo plan mostra a troca de `image`. Isso é esperado. Leia o resto do diff.
- Se a saída passar do limite de um comentário (65536 caracteres), o texto é cortado e o comentário avisa. A saída completa fica no log do job.
- PR vindo de fork não roda: não recebe token OIDC e não pode ter acesso à nuvem.
- O Terraform esconde valores marcados como `sensitive` no plan, mas o comentário mostra nomes de recursos e o id do projeto. Num repositório público, isso fica visível.

## Versões

As actions estão fixadas na tag da major (por exemplo `@v3`), conferidas no GitHub em 2026-12-05: `actions/checkout` v7, `google-github-actions/auth` v3, `google-github-actions/setup-gcloud` v3, `hashicorp/setup-terraform` v4, `github/codeql-action` v4, `actions/github-script` v9, `actions/upload-artifact` v7, `actions/download-artifact` v8. O Terraform é o 1.17.3.
