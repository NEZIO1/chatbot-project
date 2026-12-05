# Terraform domínio

Esta pasta liga o domínio `vhmac.com` aos serviços do Cloud Run:

- um registro CNAME na Hostinger para cada subdomínio, apontando para `ghs.googlehosted.com`;
- um mapeamento de domínio do Cloud Run para cada subdomínio, que emite o certificado HTTPS gerenciado.

Com os valores do `terraform.tfvars.example`, o resultado é `chatbot.hml.vhmac.com` (serviço `web`) e `api.chatbot.hml.vhmac.com` (serviço `api`).

Esta camada só roda na máquina do @euvhmac, com estado local, depois de um `plan` lido. O motivo está na spec (seção 11): o token da Hostinger controla o domínio inteiro, inclusive o e-mail, e não pode virar segredo de um repositório de outra pessoa. O CI nunca aplica esta pasta.

## O que ela não faz

Não gerencia o registro TXT de verificação do Google. Ele é um passo manual (passo 3 abaixo), de dois minutos, feito uma vez. A seção "Por que o TXT de verificação é manual" explica a análise.

Também não mexe em nada do e-mail da Hostinger (MX, SPF, DKIM, DMARC, autodiscover). Só cria e remove CNAMEs nos hosts do mapa `hosts`, e a variável recusa nomes que já existem na zona (`www`, `autodiscover`, `autoconfig`, `@`, nomes com `_`).

## Estado da zona antes do Terraform

Conferido com `dig` em 05/12/2026, direto nos servidores autoritativos (`ns1.dns-parking.com` e `ns2.dns-parking.com`):

| Nome | Tipo | Valor | TTL |
|---|---|---|---|
| `vhmac.com` | A | `216.198.79.1` | 14400 |
| `vhmac.com` | MX | `5 mx1.hostinger.com.` e `10 mx2.hostinger.com.` | 14400 |
| `vhmac.com` | TXT | `v=spf1 include:_spf.mail.hostinger.com ~all` | 3600 |
| `_dmarc.vhmac.com` | TXT | `v=DMARC1; p=none` | 3600 |
| `hostingermail-a/b/c._domainkey.vhmac.com` | CNAME | `hostingermail-*.dkim.mail.hostinger.com.` | 300 |
| `autodiscover.vhmac.com` e `autoconfig.vhmac.com` | CNAME | `*.mail.hostinger.com.` | |
| `www.vhmac.com` | CNAME | `vhmac.com.` | |
| `hml`, `chatbot.hml` e `api.chatbot.hml` | todos | sem registro nenhum | |

Não há AAAA, CAA nem curinga. Sem CAA, nada bloqueia a emissão do certificado do Google. Se um dia surgir um CAA, ele precisa autorizar `pki.goog` e `letsencrypt.org` (documentação do Cloud Run).

Antes de aplicar qualquer coisa, tire a sua própria foto da zona para comparar depois:

```bash
dig +short MX vhmac.com
dig +short TXT vhmac.com
dig +short TXT _dmarc.vhmac.com
dig +short CNAME hostingermail-a._domainkey.vhmac.com
```

`dig +short <tipo> <nome>` pergunta ao DNS e imprime só a resposta.

## Por que o TXT de verificação é manual

A pergunta era: o recurso `hostinger_dns_record` substitui o conjunto inteiro de registros de mesmo nome e tipo? Se substituísse, criar o TXT do Google na raiz apagaria o SPF e quebraria o e-mail. A resposta, lendo o provider `hostinger/hostinger` v0.1.23 (a última do registry) e a especificação da API:

1. **Criar acrescenta, por padrão.** A documentação do recurso (`docs/resources/dns_record.md`) diz que `overwrite` vale `false` por padrão, e que nesse caso "the record is appended to any records that already exist for the same `name` and `type`". Na API da Hostinger o padrão de `overwrite` é `true` (OpenAPI, `DNS.V1.Zone.UpdateRequest`), então o que protege é o provider mandar o valor dele, sempre. Versões antes da 0.1.20 mandavam `true` fixo (commit "fix(dns): set overwrite to false in DNS record creation payload"), por isso o `versions.tf` exige `~> 0.1.23`. No `dns.tf`, `overwrite = false` está escrito de forma explícita.
2. **Apagar não é cirúrgico.** O código de `deleteDNSRecord` (`hostinger/dns_record.go`) comenta que "the API can only delete a whole name/type pair at once". Ele apaga o conjunto inteiro de nome e tipo, e só depois recria os irmãos numa segunda chamada. No TXT da raiz, destruir ou substituir o registro do Google apagaria o SPF e dependeria de a segunda chamada funcionar. Se falhasse no meio, o domínio ficaria sem SPF.
3. **Quase todo argumento força recriação.** `zone`, `name`, `type`, `value`, `ttl` e `overwrite` são `ForceNew`. O TTL é lido de volta da API, e o conjunto TXT da raiz compartilha um TTL só (a API "atualiza os TTLs" dos registros existentes, segundo a OpenAPI). Qualquer divergência de TTL viraria um replace, ou seja, o caminho do item 2.

O item 1 mostra que criar seria seguro. Os itens 2 e 3 mostram que o recurso tem um caminho que apaga o SPF, e eu não posso testar a API real daqui. Então o TXT fica fora do Terraform. Para os CNAMEs não existe o problema: cada um está sozinho no próprio nome, então apagar o par nome e tipo só remove o que o Terraform criou.

Alternativa, se você preferir ter tudo no código: o Search Console aceita verificar propriedade de domínio por CNAME (na tela de verificação, escolher CNAME em "Select record type"). Um CNAME em nome novo nunca encosta no conjunto TXT da raiz e poderia virar um terceiro recurso. A spec fala em TXT, então não fiz. A decisão é sua.

Rede de segurança: a API da Hostinger tem endpoints de snapshot da zona (listar e restaurar, na OpenAPI). Este Terraform não usa nenhum.

## Pré-requisitos

- Terraform 1.17 ou mais novo.
- `I3` aplicada: os serviços `api` e/ou `web` precisam existir no Cloud Run, na `region`. O mapeamento exige que a rota exista.
- A API do Cloud Run habilitada no projeto (a camada `infra/` já faz isso).
- Credenciais do Google para o Terraform: `gcloud auth application-default login`. O login precisa ser da mesma conta que vai verificar o domínio no Search Console (a verificação vale por usuário). Se for outra, adicione essa conta como proprietária em Search Console, Configurações, Usuários e permissões.
- Um token da API da Hostinger, gerado no hPanel (documentação em developers.hostinger.com).

## Variáveis

| Variável | Padrão | Uso |
|---|---|---|
| `project_id` | nenhum | projeto GCP. Também é o `namespace` do mapeamento |
| `region` | nenhum | região dos serviços do Cloud Run. Precisa ter mapeamento nativo (`us-central1` tem) |
| `dominio` | `vhmac.com` | domínio cuja zona está na Hostinger |
| `hosts` | nenhum | mapa de host (relativo ao domínio) para o serviço do Cloud Run |
| `criar_mapeamentos` | `false` | cria os mapeamentos de domínio. Só ligue depois da verificação no Search Console |

Os valores reais ficam em `terraform.tfvars`, que o git ignora:

```bash
cp terraform.tfvars.example terraform.tfvars
```

## Token da Hostinger

O token entra só pela variável de ambiente `HOSTINGER_API_TOKEN`, que o provider lê sozinho (`provider.go`: `schema.EnvDefaultFunc("HOSTINGER_API_TOKEN", nil)`). Não existe variável Terraform para ele, não há valor em arquivo e o `provider "hostinger" {}` fica sem argumentos. A página de exemplo do provider mostra `api_token = "..."` no HCL. Não faça isso.

Para uma sessão de terminal:

```bash
read -rs HOSTINGER_API_TOKEN   # cole o token e tecle Enter; nada aparece na tela
export HOSTINGER_API_TOKEN
```

`read -s` não mostra o que você digita e não grava o token no histórico do shell. `-r` impede que o `\` seja interpretado. `export` deixa a variável visível para o `terraform`, só neste terminal. Ao terminar, rode `unset HOSTINGER_API_TOKEN` ou feche o terminal.

## Passo a passo

Só o @euvhmac roda o `apply`, sempre depois de ler o `plan`.

### 1. Aplicar só o DNS

Com `criar_mapeamentos = false` (o padrão) no `terraform.tfvars`:

```bash
terraform init
terraform plan
```

O `plan` deve mostrar apenas criações de `hostinger_dns_record.cname["..."]`, uma por host. Se aparecer qualquer outro recurso, ou a palavra `replace` ou `destroy`, pare e investigue. Se estiver certo:

```bash
terraform apply -parallelism=1
```

`-parallelism=1` faz o Terraform criar um registro por vez. Duas escritas simultâneas na mesma zona não são um problema conhecido, mas custa segundos e elimina a dúvida.

Confira:

```bash
dig +short CNAME chatbot.hml.vhmac.com
dig +short CNAME api.chatbot.hml.vhmac.com
dig +short MX vhmac.com
dig +short TXT vhmac.com
```

Os CNAMEs devem responder `ghs.googlehosted.com.`, e MX e TXT devem estar iguais à foto de antes. Rode `terraform plan` de novo: tem que dizer `No changes`. Se pedir para substituir algum CNAME por causa do `ttl`, a Hostinger guardou outro TTL. Ajuste `cname_ttl` no `dns.tf` para o valor real (só afeta CNAMEs).

### 2. Por que o DNS vai primeiro

O Cloud Run só aceita mapear um domínio que o usuário verificou no Search Console. Sem isso, a criação do mapeamento falha. Por isso o DNS vai primeiro.

### 3. Verificar o domínio no Search Console (manual)

1. Em https://search.google.com/search-console, adicione uma propriedade do tipo **Domínio** com `vhmac.com`. Ele mostra um valor `google-site-verification=...`.
2. No hPanel, na zona DNS do `vhmac.com`, **adicione** um registro: tipo `TXT`, nome `@`, conteúdo o valor copiado, TTL `3600`. Não edite nem apague o registro `v=spf1 ...`. A raiz passa a ter duas linhas TXT, e isso é normal.
3. Confira que as duas existem:

   ```bash
   dig +short TXT vhmac.com
   ```

4. Volte ao Search Console e clique em verificar. Pode demorar alguns minutos.

Não remova esse TXT depois. O Google pode checar a propriedade de novo.

### 4. Aplicar de novo com os mapeamentos

No `terraform.tfvars`, troque para `criar_mapeamentos = true` e rode:

```bash
terraform plan
terraform apply -parallelism=1
```

O `plan` deve mostrar só `google_cloud_run_domain_mapping.mapping["..."]` sendo criado. O `apply` volta quando o mapeamento aparece como `Ready=Unknown` com motivo `CertificatePending` (o provider do Google trata esse estado como sucesso, no `cloudrun_polling.go`). Ou seja, o `apply` não espera o certificado.

Se der erro de domínio não verificado, volte ao passo 3 e confira se a conta do `gcloud auth application-default login` é a mesma do Search Console. Se o `apply` falhar depois de o mapeamento existir (por exemplo `Ready:False`), o recurso fica marcado como `tainted` e o próximo `plan` propõe recriar. Leia a mensagem de erro antes de aplicar de novo.

### 5. Esperar o certificado gerenciado

A documentação do Cloud Run diz que emitir o certificado "usually takes about 15 minutes but can take up to 24 hours". Acompanhe, só leitura:

```bash
gcloud beta run domain-mappings describe \
  --domain api.chatbot.hml.vhmac.com \
  --region us-central1 \
  --project <project_id>
```

Em `status.conditions`, o mapeamento está pronto quando `Ready` é `True`. Depois:

```bash
curl -sI https://api.chatbot.hml.vhmac.com/healthz
```

A saída `mapping_resource_records` (`terraform output`) mostra o que o Google pede como registro DNS, para comparar com o CNAME criado. O mapeamento de domínio do Cloud Run ainda está em preview (o risco foi aceito na spec).

## Mapear só a `api` antes de o `web` existir

No `terraform.tfvars`, deixe só o host que já tem serviço:

```hcl
hosts = {
  "api.chatbot.hml" = "api"
}
```

Os passos 1 a 5 valem como estão, só para esse host. Quando o `web` existir, acrescente a linha `"chatbot.hml" = "web"` e aplique de novo: o Terraform cria só o CNAME e o mapeamento novos, sem tocar nos existentes. O inverso também vale: tirar um host do mapa apaga o CNAME e o mapeamento dele.

## Desfazer

`terraform destroy` remove só os CNAMEs e os mapeamentos criados aqui. O TXT manual do passo 3 e todo o e-mail ficam intactos. Mesmo assim, leia o `terraform plan -destroy` antes.

## Estado local

O estado fica em `terraform.tfstate`, nesta pasta, e o git ignora (`infra/.gitignore`). Ele não guarda o token (a configuração do provider não entra no estado), mas guarda quais registros o Terraform gerencia. Guarde uma cópia fora da pasta do repositório. Sem ela, o recurso seria recuperado com `terraform import`, que o provider da Hostinger suporta (`zone|name|type|value`).

## Verificação offline

Não chama nenhuma API e não precisa de token. Baixa os providers e valida a sintaxe e o schema:

```bash
terraform fmt -check -recursive && terraform init -backend=false && terraform validate
```

## Fontes

- Provider Hostinger v0.1.23: https://github.com/hostinger/terraform-provider-hostinger (`docs/resources/dns_record.md`, `hostinger/dns_record.go`, `hostinger/provider.go`)
- API da Hostinger (OpenAPI): https://developers.hostinger.com/openapi/openapi.json (`PUT` e `DELETE` em `/api/dns/v1/zones/{domain}`, snapshots)
- Recurso `google_cloud_run_domain_mapping`: https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/cloud_run_domain_mapping
- Mapeamento de domínio no Cloud Run: https://docs.cloud.google.com/run/docs/mapping-custom-domains
- Verificação de propriedade (Search Console): https://support.google.com/webmasters/answer/9008080
