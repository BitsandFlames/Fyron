# LLM workflows

One report can answer several research questions. Several reports can also contribute to one patient timeline. In Fyron, choose the **unit of work** first: one text, one document per question, or one group of documents. Then choose the instructions and context the model should receive.

## Document workflows

| Start with | Use | Result |
| --- | --- | --- |
| One piece of text | `agent.prompt()` | One answer string |
| A DataFrame and one question | `agent.prompt_dataframe()` | A copy of your table with an answer column |
| A table of documents and named questions | [Prompt templates and context](llm/prompts.md) | One row per applicable document and prompt |
| URLs pointing to reports | [Documents from URLs](llm/urls.md) | The same answer table after local text extraction |
| One fixed decision per report, or a classifier probability | [Decision models (System 1)](llm/decisions.md) | A validated research label or a thresholded prediction |
| Several documents or reviewed answers per patient | [Grouped summaries](llm/summaries.md) | One row per group and selected summary prompt |

## Import

The examples use Fyron Beta 6. Configure an approved model endpoint in your shell before starting Python. For an OpenAI-compatible Chat Completions service, substitute the base URL and deployed model name supplied by your administrator:

```bash
export LLM_PROVIDER=anyllm
export LLM_BASE_URL=https://model.example.org
export LLM_MODEL=example-model
# Provide LLM_API_KEY through your environment or credential manager.
```

## `LLMAgent`

```python
from fyron.llm import LLMAgent

agent = LLMAgent()
answer = agent.prompt("Quote the follow-up recommendation: Repeat imaging in six weeks.")
print(answer)
```

### Ask several questions per document

Once the first request works, give each research question a name. The template tutorial starts with a JSON file, runs two of its questions on three synthetic documents, and shows how to check the five resulting rows. [Write and run a prompt pack](llm/prompts.md)

### Start from a document URL column

For a table of links, supply `url_col` instead of `text_col`. Fyron downloads each applicable document once per call and can use separate credentials for the document service. [Read plain text or PDF from URLs](llm/urls.md)

### Summarize original documents or reviewed answers

Use original documents when the model needs their full wording. To build on reviewed extractions, select the earlier answer names and apply a summary template to the group. [Build a patient timeline](llm/summaries.md)

## Responsible Use Pattern

Use synthetic text for your first request. For research runs, check that your endpoint is approved for both the source text and the context columns. Review generated answers against the cited records before using them as labels. [Trace results and retry missing documents](../onboarding/reconciliation.md)

## Python method reference

### Constructor Parameters

| Parameter | Required | Type | Default | Description |
| --- | --- | --- | --- | --- |
| `provider` | no | `optional string` | env `LLM_PROVIDER` or `"openai"` | `"openai"`, `"anyllm"`, or `"custom"`. |
| `base_url` | no | `optional string` | env `LLM_BASE_URL` or OpenAI URL | API base URL or custom endpoint. |
| `api_key` | conditionally | `optional string` | env `LLM_API_KEY` | Required for `openai` and `anyllm` unless `auth_required=False`. |
| `model` | no | `optional string` | env `LLM_MODEL` or `"gpt-4.1-mini"` | Model name. |
| `timeout` | no | `int | None` | env `LLM_TIMEOUT` or `30` | Request timeout. |
| `extra_headers` | no | `optional dict` | `None` | Additional HTTP headers. |
| `auth_required` | no | `optional boolean` | provider-dependent | Whether missing API key should raise. |
| `verify_ssl` | no | `bool` | `True` | Verify TLS certificates. |

## `prompt` / `chat`

Sends one prompt. `chat` is an alias for `prompt`.

```python
response = agent.prompt("Quote the recommendation from this note: Repeat imaging in six weeks.")
```

| Parameter | Required | Default | Description |
| --- | --- | --- | --- |
| `user_prompt` | yes | none | Prompt text. |
| `image_path` | no | `None` | Optional image path for multimodal mode. |
| `image_paths` | no | `None` | Ordered, nonempty sequence of local image paths. Use alone with `mode="image"` or `"auto"`. |
| `file_path` | no | `None` | Optional file path for multimodal/file mode. |
| `mode` | no | `"text"` | `"text"` or a provider-supported multimodal mode. |

Returns the model response as a string.

### Compare images in one request

Use a vision-capable model that accepts several images with the `openai` or `anyllm` provider. Images follow the prompt in the order you supply, so you can refer to each one by position.

```python
answer = agent.prompt(
    "Image 1 is the baseline. Image 2 is the follow-up. "
    "Describe visible differences and flag anything you cannot compare.",
    image_paths=["previews/baseline.png", "previews/followup.png"],
    mode="image",
)
```

This returns one answer for the pair. For an independent answer per image, use `prompt_dataframe(..., image_col="image_path", mode="image")` with one image per row. The custom provider accepts one local image per request through its existing `image_base64` field.

## `prompt_dataframe`

Runs a prompt over a DataFrame text column and appends an output column.

```python
out = agent.prompt_dataframe(
    df=notes_df,
    text_col="note_text",
    prompt="Extract clinically relevant adverse events.",
    output_col="adverse_events",
    output_csv="notes_with_adverse_events.csv",
)
```

| Parameter | Required | Default | Description |
| --- | --- | --- | --- |
| `df` | yes | none | Input DataFrame. |
| `text_col` | yes | none | Column containing text. |
| `prompt` | yes | none | Prompt or instruction prepended/appended to each row. |
| `output_col` | no | `"llm_output"` | Name of generated output column. |
| `output_csv` | no | `None` | Optional CSV path to write results. |
| `format_func` | no | `None` | Callable to format prompt per row. |
| `image_col` | no | `None` | Column containing image paths. |
| `file_col` | no | `None` | Column containing file paths. |
| `mode` | no | `"text"` | Text or multimodal mode. |

Aliases: `prompt_df`, `run_prompt_on_dataframe`. Lower-level method: `run_on_dataframe`.

## `prompt_documents`

Runs a prompt over a list of text strings or file paths.

```python
results = agent.prompt_documents(
    documents=["note text", "/path/to/report.txt"],
    prompt="Summarize clinically relevant findings.",
    output_csv="doc_summaries.csv",
)
```

| Parameter | Required | Default | Description |
| --- | --- | --- | --- |
| `documents` | yes | none | List of text strings or file paths. |
| `prompt` | yes | none | Prompt applied to each document. |
| `output_csv` | no | `None` | Optional CSV output. |
| `mode` | no | `"text"` | Text or multimodal mode. |

Alias/lower-level method: `run_on_documents`.

## `prompt_directory`

Runs a prompt over files in a directory.

```python
results = agent.prompt_directory(
    input_dir="notes",
    prompt="Extract diagnoses.",
    glob="*.txt",
)
```

| Parameter | Required | Default | Description |
| --- | --- | --- | --- |
| `input_dir` | yes | none | Directory to scan. |
| `prompt` | yes | none | Prompt applied to each file. |
| `glob` | no | `"*.txt"` | File pattern. |
| `mode` | no | `"text"` | Text or multimodal mode. |

Alias: `run_on_directory`.

## Practical Tips

Save the exact prompt pack and model configuration used for the study. Keep document IDs and source mappings with your reviewed results. [Audit and provenance](audit.md#minimal-example)

## LLMs and Agents

If the next document to read depends on an earlier answer, the [agent harness tutorial](llm/harness.md) shows how to let a model choose among registered Python functions. To help a coding assistant write Fyron scripts, start with the [Fyron skill](../agent-skill.md) or the [AI Assistant Guide](../agents.md).
