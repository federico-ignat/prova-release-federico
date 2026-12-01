name: Genera PDF Release Notes per ISO 27001

on:
  workflow_dispatch:
    inputs:
      tag_name:
        description: Tag della release
        required: true
        default: v0.0-test
      release_name:
        description: Titolo della release
        required: false
        default: Rilascio di prova
  release:
    types: [published]

permissions:
  contents: write
  pull-requests: read
  deployments: read

concurrency:
  group: release-pdf-${{ github.event.release.tag_name || inputs.tag_name }}
  cancel-in-progress: false

jobs:
  verifica-major:
    runs-on: ubuntu-latest
    outputs:
      tag_name: ${{ steps.check.outputs.tag_name }}
      is_major: ${{ steps.check.outputs.is_major }}
    steps:
      - name: Verifica che sia una Major Release
        id: check
        shell: bash
        env:
          EVENT_NAME: ${{ github.event_name }}
          EVENT_TAG: ${{ github.event.release.tag_name }}
          INPUT_TAG: ${{ inputs.tag_name }}
        run: |
          if [ "$EVENT_NAME" = "release" ]; then
            tag_name="${EVENT_TAG:-}"
          else
            tag_name="${INPUT_TAG:-}"
          fi

          if [ -z "$tag_name" ]; then
            echo "::error::Il tag della release è vuoto."
            exit 1
          fi

          # Major: vN.0 oppure vN.0.0 (adatta la regex al tuo schema di versionamento)
          is_major=false
          if [[ "$tag_name" =~ ^v?[0-9]+(\.0){1,2}$ ]]; then
            is_major=true
          fi
          # Il lancio manuale serve per i test: genera sempre il documento
          if [ "$EVENT_NAME" = "workflow_dispatch" ]; then
            is_major=true
          fi

          if [ "$is_major" = "false" ]; then
            echo "Il tag $tag_name non è una Major Release: documenti SSI-8x non generati."
          fi

          printf 'tag_name=%s\n' "$tag_name" >> "$GITHUB_OUTPUT"
          printf 'is_major=%s\n' "$is_major" >> "$GITHUB_OUTPUT"

  build-pdf:
    needs: verifica-major
    if: needs.verifica-major.outputs.is_major == 'true'
    runs-on: ubuntu-latest
    timeout-minutes: 15

    steps:
      - name: Checkout del codice
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Verifica che il tag esista
        shell: bash
        env:
          TAG_NAME: ${{ needs.verifica-major.outputs.tag_name }}
        run: |
          git fetch --tags --force
          if ! git rev-parse --verify "refs/tags/${TAG_NAME}" >/dev/null 2>&1; then
            echo "::error::Il tag ${TAG_NAME} non esiste nel repository."
            exit 1
          fi

      - name: Configura Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.10"

      - name: Installa libreria PDF
        run: python -m pip install --disable-pip-version-check reportlab

      - name: Genera il documento PDF di rilascio
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          REPOSITORY: ${{ github.repository }}
          TAG_NAME: ${{ needs.verifica-major.outputs.tag_name }}
          RELEASE_NAME: ${{ github.event.release.name || inputs.release_name }}
          RELEASE_DATE: ${{ github.event.release.published_at }}
          # Variabili da creare in Settings > Secrets and variables > Actions > Variables
          # (uno o più login GitHub separati da virgola)
          DEPLOYMENT_OWNER: ${{ vars.DEPLOYMENT_OWNER }}
          BACKUP_DEPLOYMENT_OWNER: ${{ vars.BACKUP_DEPLOYMENT_OWNER }}
          ICT_MANAGER: ${{ vars.ICT_MANAGER }}
          PDF_AUTHOR: ${{ vars.PDF_AUTHOR }}
        run: python3 scripts/genera_scheda_rilascio.py

      - name: Allega PDF ed Excel alla Release
        uses: softprops/action-gh-release@v2
        with:
          tag_name: ${{ needs.verifica-major.outputs.tag_name }}
          files: |
            Scheda_Rilascio_*.pdf
            Gestione_cambiamenti.xlsx.ods
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}

      - name: Conserva i documenti come artefatto della release
        uses: actions/upload-artifact@v4
        with:
          name: documenti-release-${{ needs.verifica-major.outputs.tag_name }}
          path: |
            Scheda_Rilascio_*.pdf
            Gestione_cambiamenti.xlsx.ods
          if-no-files-found: error
          retention-days: 90
