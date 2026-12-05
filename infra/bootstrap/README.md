# Terraform bootstrap

Esta pasta cria a base que o resto da infra precisa para existir:

- o projeto GCP, já vinculado à conta de billing;
- as sete APIs que o próprio bootstrap usa: Cloud Resource Manager, Service Usage, Cloud Billing, Cloud Billing Budget, Cloud Storage, IAM, IAM Credentials e Security Token Service;
- o bucket `<project_id>-tfstate`, privado e versionado, que guarda o estado remoto do Terraform;
- o alerta de orçamento mensal em BRL, com avisos em 50%, 90% e 100%, restrito a este projeto;
- a autenticação do GitHub Actions: um Workload Identity Pool, o provedor OIDC do GitHub e duas service accounts, `github-planner` e `github-deployer`.

Ela roda uma vez, na máquina do dono. O resto da infra fica em `infra/` e usa o bucket criado aqui. A autenticação do CI mora nesta camada porque o CI não consegue criar a própria identidade.

## Por que o bootstrap tem estado local no começo

O bucket do estado é criado pelo Terraform, mas o Terraform precisa de um lugar para guardar o estado antes do bucket existir. É um problema de ovo e galinha. A saída é rodar a primeira vez com estado local (um arquivo `terraform.tfstate` nesta pasta) e depois mover esse estado para o bucket que acabou de nascer. O passo a passo está mais abaixo.

## Pré-requisitos

- Conta de billing ativa. Sem ela o `apply` falha e nada é criado.
- Terraform 1.17 ou mais novo.
- Credenciais do Google para o Terraform: `gcloud auth application-default login`. Esse comando só faz login, não cria nada no GCP.
- A conta logada precisa de `roles/billing.admin` na conta de billing. Esse papel cobre os dois usos: vincular o projeto ao billing e criar o orçamento. Só `roles/billing.user` bastaria para o vínculo, mas não para o orçamento.
- Projeto pessoal, sem organização. Por isso o `google_project` não tem `org_id` nem `folder_id`.

## Variáveis

| Variável | Padrão | Uso |
|---|---|---|
| `billing_account_id` | nenhum | ID da conta de billing, formato `XXXXXX-XXXXXX-XXXXXX` |
| `project_id` | nenhum | ID único do projeto. Também é o prefixo do bucket |
| `region` | nenhum | região do bucket. A mesma do modelo escolhido no Vertex AI (seção 8 da spec) |
| `budget_amount_brl` | `200` | orçamento mensal, em reais inteiros |
| `github_repository` | nenhum | repositório que pode se autenticar pelo GitHub Actions, no formato `dono/repo` |

Os valores reais ficam em `terraform.tfvars`, que o git ignora. Copie o exemplo e preencha:

```bash
cp terraform.tfvars.example terraform.tfvars
```

## Verificação offline

Não chama a nuvem. Só valida a sintaxe e o schema do provider:

```bash
terraform fmt -check -recursive && terraform init -backend=false && terraform validate
```

## Os três passos

Só o @euvhmac roda o `apply`, e sempre depois de ler um `plan`.

### 1. Apply com estado local

```bash
terraform init
terraform plan
terraform apply
```

O `plan` mostra o que será criado: o projeto, as sete APIs, o bucket, o orçamento, o pool e o provedor de identidade, as duas service accounts e os papéis delas. Leia antes de aprovar o `apply`.

Duas coisas que podem acontecer na primeira execução:

- O orçamento pode falhar com erro 403 logo depois de a API `billingbudgets` ser habilitada, porque a permissão leva alguns segundos para propagar. Espere um minuto e rode `terraform apply` de novo. É seguro repetir: o Terraform só cria o que faltou.
- O provider `google` tem um alias `billing` com `user_project_override`. Ele existe só para o orçamento: a API de orçamento recusa credenciais de usuário se a chamada não for cobrada de um projeto com a API ligada.

Ao final, `terraform output` mostra `project_id` e `tfstate_bucket`.

### 2. Migrar o estado para o bucket

Crie o arquivo `backend.tf` nesta pasta. O bloco é parcial de propósito: o nome do bucket entra na linha de comando, então nenhum valor real vai para o git. O prefixo `bootstrap` separa o estado desta camada do estado da base (`infra/`), que usa o prefixo `infra` no mesmo bucket.

```hcl
terraform {
  backend "gcs" {
    prefix = "bootstrap"
  }
}
```

Depois migre:

```bash
terraform init -migrate-state -backend-config="bucket=$(terraform output -raw tfstate_bucket)"
```

O Terraform pergunta se deve copiar o estado existente para o novo backend. Responda `yes`.

O `backend.tf` pode ser commitado depois, porque não tem valor real. Quem clonar o repositório e precisar rodar o bootstrap de novo passa o bucket no mesmo `-backend-config`.

### 3. Apagar o estado local

Confira que o estado agora lê do bucket:

```bash
terraform state list
```

A saída deve listar o projeto, as APIs, o bucket, o orçamento, o pool, o provedor e as service accounts. Só então apague os arquivos locais, que ficaram para trás:

```bash
rm terraform.tfstate terraform.tfstate.backup
```

O estado tem informação da infra e, nas outras camadas, a senha do banco. Deixar uma cópia solta na máquina derrota o propósito do bucket privado.

## Autenticação do GitHub Actions

O CI não guarda chave JSON. Cada job do GitHub Actions recebe um token OIDC de curta duração, e o Google troca esse token pelas credenciais de uma service account (Workload Identity Federation). O provedor só aceita tokens do repositório informado em `github_repository`. Tokens de qualquer outro repositório são recusados antes de chegar a uma permissão.

Depois do `apply`, três saídas alimentam o workflow. Nenhuma é segredo, então podem ir como variáveis do repositório no GitHub:

```bash
terraform output workload_identity_provider
terraform output planner_service_account
terraform output deployer_service_account
```

### Por que duas identidades

Código de pull request é código não revisado. Se ele rodasse com poder de escrita, qualquer PR poderia alterar a nuvem. Por isso são duas service accounts:

| Identidade | Quem pode usar | O que pode fazer |
|---|---|---|
| `github-planner` | qualquer ref do repositório (usada em pull requests) | ler o projeto (`roles/viewer`), ler as políticas de IAM (`roles/iam.securityReviewer`, porque o `viewer` não lê a política de um bucket) e ler o estado (`roles/storage.objectViewer` no bucket). Não escreve em nada |
| `github-deployer` | só a branch `master` | rodar o `apply` da camada base (Cloud Run, a VM do banco com rede e disco, o bucket de backup, Secret Manager, Artifact Registry, Cloud Scheduler, service accounts, IAM do projeto e Service Usage) e escrever no estado (`roles/storage.objectAdmin` no bucket) |

A separação vale porque a permissão de personificar o `github-deployer` exige que o token venha de `refs/heads/master` do repositório. O provedor expõe um atributo `repo_ref` (repositório mais ref) justamente para uma única regra dizer "este repositório, esta branch".

### Proteção da `master` é requisito de segurança

O `github-deployer` tem `roles/resourcemanager.projectIamAdmin` e `roles/iam.serviceAccountAdmin`. Na prática, quem controla a `master` controla o projeto inteiro. Então a proteção da branch faz parte do desenho de segurança, não é só boa prática:

- exigir pull request com aprovação do outro dono antes do merge;
- bloquear push direto e `--force` na `master`;
- aplicar a regra também aos administradores do repositório.

Sem isso, qualquer commit na `master` roda com poder de dono.

### O planner lê o estado, e o estado tem segredos

Para rodar `terraform plan`, o planner precisa ler o estado, e o estado guarda valores secretos, como a senha do banco gerada pelo Terraform. Portanto o planner consegue ler esses valores. Na prática, quem consegue abrir um PR a partir de uma branch do próprio repositório pode editar o workflow e ler o estado com a identidade do planner. Para um repositório de uma dupla, com os dois donos de confiança, esse risco é aceito. Se o repositório passar a ter outros colaboradores com acesso de escrita, essa decisão precisa ser revista.

O planner não tem permissão de escrita no bucket, então o `plan` em CI precisa de `-lock=false`. Sem isso, o Terraform tenta criar o arquivo de lock no bucket e falha com permissão negada.

## Proteções contra destruição

- O projeto tem `deletion_policy = "PREVENT"`, então `terraform destroy` se recusa a apagá-lo.
- O bucket tem `prevent_destroy`. Perder o bucket é perder o registro de tudo que o Terraform criou.

Para desmontar tudo de propósito, é preciso remover essas duas travas no código antes, e isso passa por PR.

## O que o orçamento mede

- Moeda BRL, período mensal, filtrado ao projeto criado aqui.
- Os créditos são excluídos do cálculo (`EXCLUDE_ALL_CREDITS`). O alerta acompanha o gasto bruto, ou seja, quanto do crédito limitado está sendo consumido, e não o valor que sobraria na fatura depois de descontar os créditos.
- Sem canais de notificação configurados, o GCP avisa por e-mail os administradores e usuários da conta de billing. O e-mail não aparece em nenhum arquivo do repositório.
- O orçamento só avisa. Ele não bloqueia nem desliga nenhum serviço.
