# Terraform bootstrap

Esta pasta cria a base que o resto da infra precisa para existir:

- o projeto GCP, já vinculado à conta de billing;
- as quatro APIs que o próprio bootstrap usa (Cloud Resource Manager, Service Usage, Cloud Billing Budget e Cloud Storage);
- o bucket `<project_id>-tfstate`, privado e versionado, que guarda o estado remoto do Terraform;
- o alerta de orçamento mensal em BRL, com avisos em 50%, 90% e 100%, restrito a este projeto.

Ela roda uma vez. O resto da infra fica em `infra/` e usa o bucket criado aqui.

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

O `plan` mostra o que será criado: o projeto, as quatro APIs, o bucket e o orçamento. Leia antes de aprovar o `apply`.

Duas coisas que podem acontecer na primeira execução:

- O orçamento pode falhar com erro 403 logo depois de a API `billingbudgets` ser habilitada, porque a permissão leva alguns segundos para propagar. Espere um minuto e rode `terraform apply` de novo. É seguro repetir: o Terraform só cria o que faltou.
- O provider `google` tem um alias `billing` com `user_project_override`. Ele existe só para o orçamento: a API de orçamento recusa credenciais de usuário se a chamada não for cobrada de um projeto com a API ligada.

Ao final, `terraform output` mostra `project_id` e `tfstate_bucket`.

### 2. Migrar o estado para o bucket

Crie o arquivo `backend.tf` nesta pasta. O bloco é parcial de propósito: o nome do bucket entra na linha de comando, então nenhum valor real vai para o git.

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

A saída deve listar o projeto, as APIs, o bucket e o orçamento. Só então apague os arquivos locais, que ficaram para trás:

```bash
rm terraform.tfstate terraform.tfstate.backup
```

O estado tem informação da infra e, nas outras camadas, a senha do banco. Deixar uma cópia solta na máquina derrota o propósito do bucket privado.

## Proteções contra destruição

- O projeto tem `deletion_policy = "PREVENT"`, então `terraform destroy` se recusa a apagá-lo.
- O bucket tem `prevent_destroy`. Perder o bucket é perder o registro de tudo que o Terraform criou.

Para desmontar tudo de propósito, é preciso remover essas duas travas no código antes, e isso passa por PR.

## O que o orçamento mede

- Moeda BRL, período mensal, filtrado ao projeto criado aqui.
- Os créditos são excluídos do cálculo (`EXCLUDE_ALL_CREDITS`). O alerta acompanha o gasto bruto, ou seja, quanto do crédito limitado está sendo consumido, e não o valor que sobraria na fatura depois de descontar os créditos.
- Sem canais de notificação configurados, o GCP avisa por e-mail os administradores e usuários da conta de billing. O e-mail não aparece em nenhum arquivo do repositório.
- O orçamento só avisa. Ele não bloqueia nem desliga nenhum serviço.
