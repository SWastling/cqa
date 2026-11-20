# cqa

## Synopsis
Extract results from Siemens MRI Coil Customer QA PDF or XML files

## Usage

```bash
cqa [-h] [--version] [-log_level] [-o] c
```
- `c`: QA file(s)

## Options
- `-h`: display help message
- `--version`: show version
- `-log_level`: set the logging level (default: `WARNING`)
- `-o`: write the results into directory (default: `cqa_results`)

## Description
Extract signal-to-noise ratio, brightness and transmitter amplitude for each coil element from Siemens MRI customer 
QA PDF and/or XML files and plot them over time to monitor coil performance.

> [!TIP]
> On MR systems running Syngo VE11 software the results of the RF coil customer QA are saved in `XML` files which are 
> stored in folders organised by the date and time if the test in: 
> `C:\Medcom\config\MRIService\MRSeso\site\Reports\Workflows\QA`

> [!TIP] 
> On MR systems running Syngo XA software the results of the RF coil customer QA can be stored in `PDF` files by:
> 1. Opening the Administration Portal using the username and password provided by Siemens Healthineers
> 2. Opening Service Reports:
> ![](./images/open_service_reports.png)
> 3. Selecting the QA test:
> ![](./images/open_qa_test_results.png)
> 4. Clicking the `Show PDF` button to generate and save the report as a `PDF` file

## Installing
1. Create a new virtual environment in which to install `cqa`:

    ```bash
    uv venv cqa-venv
    ```
   
2. Activate the virtual environment:

    ```bash
    source cqa-venv/bin/activate
    ```

3. Install using `uv pip`:
    ```bash
    uv pip install git+https://github.com/SWastling/cqa.git
    ```
   
> [!TIP]
> You can also run `cqa` without installing it using 
>[uvx](https://docs.astral.sh/uv/guides/tools/) i.e. with the command 
>`uvx --from  git+https://github.com/SWastling/cqa.git cqa`

## License
See [MIT license](./LICENSE)

## Authors and Acknowledgements
Written by [Stephen Wastling](mailto:stephen.wastling@ed.ac.uk)
