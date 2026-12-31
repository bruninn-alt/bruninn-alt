# Atividade no perfil

[`scripts/activity.py`](../scripts/activity.py) consulta o GitHub, desenha a faixa e atualiza o trecho entre os marcadores `atividade` dos dois READMEs. Usa apenas a biblioteca padrão do Python.

## O que cada número significa

- **Contribuições:** soma dos dias devolvidos pelo calendário público do GitHub, no intervalo indicado no texto.
- **Sequência atual:** dias seguidos com contribuição até hoje, ou até ontem se hoje ainda estiver zerado.
- **Maior sequência:** a maior dentro do mesmo intervalo, não de toda a conta.
- **Linguagens:** bytes de código dos repositórios públicos próprios, somados antes do cálculo dos percentuais. Ficam de fora forks, arquivados e este perfil. Tamanho não mede proficiência.

## A animação

Um losango vermelho e dois pulsos percorrem os dias com atividade, três vezes, e param. As cores das células não mudam. Quem pede menos movimento no sistema vê só a faixa, e há arquivos `-static` sem animação. Os SVGs não têm scripts.

## O banner

As letras do nome surgem uma a uma, os pontos do retrato se juntam e a frase aparece palavra por palavra. Os deslocamentos são curtos para não dar trancos em computadores ocupados. Tudo acontece uma vez, em menos de quatro segundos. Há versões `-static` para quem pede menos movimento no sistema.

## Atualizar

O fluxo [`activity.yml`](../.github/workflows/activity.yml) roda todos os dias e também pode ser iniciado em **Actions → Atividade → Run workflow**. Ele só cria um commit se os dados mudarem, com a identidade do robô do GitHub.

No computador, com o [GitHub CLI](https://cli.github.com/) autenticado:

```powershell
$env:GITHUB_TOKEN = gh auth token
python scripts/activity.py
Remove-Item Env:GITHUB_TOKEN
python -m unittest discover -s tests
```

Se a API falhar, os arquivos anteriores são mantidos e o fluxo termina com erro, informando a última data válida.

## Créditos

- Ícones: [Devicon 2.18.0](https://github.com/devicons/devicon), licença MIT. O verde do Django foi ajustado para cada tema. O [texto da licença](LICENCA-DEVICON.txt) acompanha os arquivos. As marcas pertencem aos seus donos.
- Letras do banner: DM Sans e JetBrains Mono, ambas sob a SIL Open Font License 1.1, convertidas em contornos.
- Retrato em retícula, banner e animação: feitos para este perfil. O retrato é de uso pessoal.
