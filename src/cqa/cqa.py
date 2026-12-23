import argparse
import csv
import importlib.metadata
import logging
import pathlib
import sys
import textwrap
import warnings
import xml.etree.ElementTree as ET
from datetime import datetime as dt

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pdfplumber
from matplotlib.backends.backend_pdf import PdfPages

warnings.filterwarnings(
    "ignore",
    message="no explicit representation of timezones available for np.datetime64",
    category=UserWarning,
)


__version__ = importlib.metadata.version("cqa")

# initialise logging and set level of logging messages from matplotlib and pdfplumber
logger = logging.getLogger(__name__)
logging.getLogger("matplotlib").setLevel(logging.WARNING)
logging.getLogger("PIL").setLevel(logging.WARNING)
logging.getLogger("pdfplumber").setLevel(logging.WARNING)
logging.getLogger("pdfminer").setLevel(logging.WARNING)


def demographics_table_to_dict(tbl):

    # create a pandas DataFrame from the table formatted as a list of lists
    df = pd.DataFrame(
        tbl[2:],
        columns=[
            "customer_key",
            "customer",
            "system_key",
            "system",
            "service_key",
            "service",
        ],
    )

    # clean up the data by replacing new lines with spaces and converting blank cells to NaN
    df = df.replace("\n", " ", regex=True)
    df = df.replace("", np.nan)

    # split into the three sub-tables, 'customer' columns 0-1, 'system' columns 2-3 and 'service' columns 4-5
    customer_df = df[["customer_key", "customer"]].copy()
    system_df = df[["system_key", "system"]].copy()
    service_df = df[["service_key", "service"]].copy()

    # remove rows containing NaN in all three sub-tables
    customer_df.dropna(inplace=True)
    system_df.dropna(inplace=True)
    service_df.dropna(inplace=True)

    # set the index of the subtables to the key
    customer_df.set_index("customer_key", inplace=True)
    system_df.set_index("system_key", inplace=True)
    service_df.set_index("service_key", inplace=True)

    # fix the email address which is wrapped over multiple lines in the PDF
    service_df.loc["E-Mail"] = service_df.loc["E-Mail"].item().replace(" ", "")

    # return a nested dictionary with keys 'customer', 'system' and 'service'
    return customer_df.to_dict() | system_df.to_dict() | service_df.to_dict()


def cli():

    parser = argparse.ArgumentParser(
        prog="cqa",
        description="Extract results from Siemens MRI Coil Customer QA PDF or XML files",
    )

    parser.add_argument(
        "c",
        nargs="+",
        help="QA file(s)",
        type=pathlib.Path,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f" version {__version__}",
    )

    parser.add_argument(
        "-log_level",
        choices=["DEBUG", "INFO", "WARNING"],
        default="WARNING",
        help="set the logging level (default: %(default)s)",
    )

    parser.add_argument(
        "-o",
        type=pathlib.Path,
        default="cqa_results",
        metavar="DIR",
        help="write the results into directory DIR (default: %(default)s)",
    )

    if len(sys.argv) == 1:
        sys.argv.append("-h")

    args = parser.parse_args()

    logging.basicConfig(
        format="[%(asctime)s] [%(levelname)s] %(message)s", level=args.log_level.upper()
    )

    out_dp = args.o.resolve()
    logger.debug(f"creating results directory '{out_dp}'")
    out_dp.mkdir(parents=True, exist_ok=True)

    rows = []
    for cqa_fp in args.c:
        logger.debug(f"processing file '{cqa_fp.name}'")

        if cqa_fp.suffix == ".pdf":
            current_element = {}
            with pdfplumber.open(cqa_fp) as pdf:
                # Extract info from report cover page
                page1 = pdf.pages[0]
                page1_text = page1.extract_text()
                page1_text_lines = page1_text.split("\n")

                report_title = page1_text_lines[1]
                if (
                    report_title != "Customer Quality Assurance"
                    and report_title != "Coil Quality Assurance"
                ):
                    logger.debug(
                        f"report title on cover page of '{cqa_fp.name}' is not 'Coil Quality Assurance' or 'Customer Quality Assurance' skipping"
                    )
                    continue

                # Extract info from the two tables on page 2
                # The first table is the Demographical Data
                page2 = pdf.pages[1]
                page2_tables = page2.extract_tables()
                if page2_tables[0][0][0] == "Demographical Data":
                    demographics_info = demographics_table_to_dict(page2_tables[0])
                else:
                    logger.debug(
                        "Demographical Data table not found on page 2 skipping"
                    )
                    continue

                # The second table is the Summary which contains the date and time of the QA test
                if (page2_tables[1][0][0] == "Summary") and (
                    page2_tables[1][1][0] == "Function"
                ):
                    cqa_datetime = dt.strptime(
                        page2_tables[1][2][1], "%m/%d/%Y %I:%M:%S %p"
                    )
                else:
                    logger.debug(
                        f"test summary table not found on page 2 of '{cqa_fp.name}' skipping"
                    )
                    continue

                # Extract info from the two tables on page 3
                # The first table is a summary containing a list of the protocols in rows 3 to 1 before the end
                page3 = pdf.pages[2]
                page3_tables = page3.extract_tables()
                if (page3_tables[0][0][0] == "Summary") and (
                    page3_tables[0][1][1] == "Status"
                ):
                    protocols = []
                    for row in page3_tables[0][2:-1]:
                        protocols.append(row[0])
                else:
                    logger.debug(
                        f"results summary table not found on page 3 of '{cqa_fp.name}' skipping"
                    )
                    continue

                protocol_headings = []
                for idx, protocol in enumerate(protocols, 1):
                    protocol_headings.append(f"1.2.{idx} {protocol}")

                # The second table contains the coil info
                if page3_tables[1][0][0] == "Coil Info":
                    coil_id = page3_tables[1][2][0]
                    coil_sn = page3_tables[1][2][1]
                    coil_pn = page3_tables[1][2][2]
                else:
                    logger.debug(
                        f"coil info table not found on page 3 of '{cqa_fp.name}' skipping"
                    )
                    continue

                # loop over page 3 onwards (ignoring the final page) to find the results tables for each protocol
                # and coil element combination
                all_lines = []
                for page_num, page in enumerate(pdf.pages[2:-1], 3):
                    text = page.extract_text()[1:-1]
                    lines = text.split("\n")[
                        1:-1
                    ]  # ignore the header and footer lines on each page
                    all_lines.extend(lines)

                # remove lines 'Signal', 'Variable [V]' and 'S_t_a_t_u_s.NotOkError.9.S_t_a_t_u_s'
                all_lines = list(filter(lambda a: a != "Signal", all_lines))
                all_lines = list(filter(lambda a: a != "Variable [V]", all_lines))
                all_lines = list(
                    filter(
                        lambda a: a != "S_t_a_t_u_s.NotOkError.9.S_t_a_t_u_s", all_lines
                    )
                )

                details_idx = all_lines.index("1.2 Details")
                results_lines = all_lines[details_idx + 1 :]

                for res_line_idx, res_line in enumerate(results_lines):
                    if "Protocol:" in res_line:
                        protocol_fullname = res_line.split(": ")[1]
                        if "\\" in protocol_fullname:
                            protocol_name = protocol_fullname.split("\\")[1]
                        else:
                            protocol_name = protocol_fullname
                        protocol_name = protocol_name.replace("099", "").replace(
                            "_", ""
                        )

                    if "S/N" in res_line:
                        # look at the four lines before the line containing "S/N" to find the current coil element
                        for ii in range(1, 5):
                            if "Elem:" in results_lines[res_line_idx - ii]:
                                raw_elem_name = results_lines[res_line_idx - ii]
                                n_lines_before = ii
                                continue

                        if n_lines_before == 1:
                            elem_name = raw_elem_name.split(": ")[1]
                        else:
                            elem_name = ""
                            for jj in range(n_lines_before - 1, 0, -1):
                                elem_name += results_lines[res_line_idx - jj]

                        elem_name = elem_name.replace("_", "")

                        if (
                            "Parabola Fit With Noise Image"
                            in results_lines[res_line_idx + 1]
                        ):
                            snr_tol = float(
                                results_lines[res_line_idx + 2]
                                .split("≥ ")[1]
                                .split(" ")[0]
                            )
                            snr = float(results_lines[res_line_idx + 3].split(" ")[0])

                            if "Tolerance:" in results_lines[res_line_idx + 6]:
                                # for the combined coil element results there is a line for the brightness tolerance which
                                # we skip past i.e. line + 5 rather than line + 4
                                brightness = float(
                                    results_lines[res_line_idx + 7].replace(",", "")
                                )
                                transmitter_amp = float(
                                    results_lines[res_line_idx + 9].replace(
                                        "Transmitter Amplitude ", ""
                                    )
                                )
                            else:
                                brightness = float(
                                    results_lines[res_line_idx + 6]
                                    .replace(",", "")
                                    .split(" ")[0]
                                )
                                transmitter_amp = float(
                                    results_lines[res_line_idx + 8].replace(
                                        "Transmitter Amplitude ", ""
                                    )
                                )

                        else:
                            snr_tol = float(
                                results_lines[res_line_idx + 2].split("≥ ")[1]
                            )
                            snr = float(results_lines[res_line_idx + 3])

                            if "Tolerance:" in results_lines[res_line_idx + 6]:
                                # for the combined coil element results there is a line for the brightness tolerance which
                                # we skip past i.e. line + 7 rather than line + 6
                                brightness = float(
                                    results_lines[res_line_idx + 7].replace(",", "")
                                )
                                transmitter_amp = float(
                                    results_lines[res_line_idx + 9].replace(
                                        "Transmitter Amplitude ", ""
                                    )
                                )
                            else:
                                brightness = float(
                                    results_lines[res_line_idx + 6].replace(",", "")
                                )
                                transmitter_amp = float(
                                    results_lines[res_line_idx + 8].replace(
                                        "Transmitter Amplitude ", ""
                                    )
                                )

                        current_element = {
                            "File": cqa_fp.name,
                            "System ID": demographics_info["system"]["Serial Number"],
                            "System Software Version": demographics_info["system"][
                                "Software Version"
                            ],
                            "DateTime": cqa_datetime,
                            "Protocol": protocol_name,
                            "Coil ID": coil_id,
                            "Coil Serial Number": coil_sn,
                            "Coil Part Number": coil_pn,
                            "Coil Element": elem_name,
                            "SNR": snr,
                            "SNR Tolerance": snr_tol,
                            "Brightness": brightness,
                            "Transmitter Amplitude": transmitter_amp,
                        }

                    if (
                        current_element.get("SNR")
                        and current_element.get("SNR Tolerance")
                        and current_element.get("Brightness")
                        and current_element.get("Transmitter Amplitude")
                    ):
                        rows.append(current_element)

                    current_element = {}  # reset

        elif cqa_fp.suffix == ".xml":
            current_coil = {}
            current_element = {}

            tree = ET.parse(cqa_fp)
            root = tree.getroot()

            # remove the timezone information and microseconds as it's not needed
            cqa_datetime = dt.fromisoformat(root.attrib["Start"]).replace(tzinfo=None).replace(microsecond=0)

            for child in root:
                if "ID" in child.attrib:
                    # get the system ID
                    if child.attrib["ID"] == "Common.SfProgram.SystemSerialNumber":
                        for grandchild in child:
                            system_id = grandchild.text
                        continue

                    # get the coil name
                    if child.attrib["ID"].endswith("CoilInfo-Entry1.CoilType"):
                        for grandchild in child:
                            current_coil["id"] = grandchild.text
                        continue

                    # get the coil serial number
                    if child.attrib["ID"].endswith("CoilInfo-Entry1.SerialNumber"):
                        for grandchild in child:
                            current_coil["sn"] = grandchild.text
                        continue

                    # get the coil part number
                    if child.attrib["ID"].endswith("CoilInfo-Entry1.PartNumber"):
                        for grandchild in child:
                            current_coil["pn"] = grandchild.text
                        continue

                if "RefTable" in child.attrib:
                    # get the SNR and SNR Tolerance of the coil element
                    if child.attrib["RefTable"].endswith("EvaResultsSN"):
                        current_protocol = child.attrib["RefTable"].split("-")[1][3:]
                        elem_name = child.attrib["RefTable"].split("-")[3]
                        current_element = {
                            "File": cqa_fp.name,
                            "System ID": system_id,
                            "System Software Version": "unknown",
                            "DateTime": cqa_datetime,
                            "Protocol": current_protocol,
                            "Coil ID": current_coil["id"],
                            "Coil Serial Number": current_coil["sn"],
                            "Coil Part Number": current_coil["pn"],
                            "Coil Element": elem_name,
                            "SNR": "",
                            "SNR Tolerance": "",
                            "Brightness": "",
                            "Transmitter Amplitude": "",
                        }

                        for grandchild in child:
                            if grandchild.tag == "Value":
                                current_element["SNR"] = float(grandchild.text)

                            if grandchild.tag == "Range":
                                current_element["SNR Tolerance"] = float(
                                    grandchild.attrib["Min"]
                                )
                        continue

                    # get the Brightness of the coil element
                    if child.attrib["RefTable"].endswith("EvaResultsBrightness"):
                        for grandchild in child:
                            if grandchild.tag == "Value":
                                current_element["Brightness"] = float(grandchild.text)
                        continue

                # get the Transmitter Amplitude of the coil element
                if "ID" in child.attrib:
                    if child.attrib["ID"].endswith("TransAmpl"):
                        for grandchild in child:
                            current_element["Transmitter Amplitude"] = float(
                                grandchild.text
                            )
                        continue

                if (
                    current_element.get("SNR")
                    and current_element.get("SNR Tolerance")
                    and current_element.get("Brightness")
                    and current_element.get("Transmitter Amplitude")
                ):
                    rows.append(current_element)
                    current_element = {}  # reset

        else:
            logger.debug(f"skipping '{cqa_fp.name}' as it is not a PDF or XML file")
            continue

    # write data to pandas DataFrame and to a CSV file
    if not rows:
        logger.error("No data extracted. Please check the PDF/XML structure.")
        sys.exit(1)

    fieldnames = [
        "File",
        "System ID",
        "System Software Version",
        "DateTime",
        "Protocol",
        "Coil ID",
        "Coil Serial Number",
        "Coil Part Number",
        "Coil Element",
        "SNR",
        "SNR Tolerance",
        "Brightness",
        "Transmitter Amplitude",
    ]

    csv_fp = out_dp / "results.csv"
    logger.debug(f"saving results to CSV file: '{csv_fp}'")
    with open(csv_fp, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    # put the data into a pandas DataFrame
    df = pd.DataFrame(rows)
    df["Coil ID and Serial Number"] = df["Coil ID"] + " " + df["Coil Serial Number"]

    unique_rf_coils = sorted(df["Coil ID and Serial Number"].unique())
    n_rf_coils = len(unique_rf_coils)

    logger.debug(f"creating timeseries plots for {n_rf_coils} RF coils:")
    for rf_coil_name_and_sn in unique_rf_coils:
        coil_sn_filtered_df = df[df["Coil ID and Serial Number"] == rf_coil_name_and_sn]
        coil_results_pdf_fp = out_dp / f"{rf_coil_name_and_sn.replace(' ', '_')}.pdf"
        with PdfPages(coil_results_pdf_fp) as pdf:
            rf_coil_name_and_sn_str = f"{rf_coil_name_and_sn.split(' ')[0].replace('_', ' ')} ({rf_coil_name_and_sn.split(' ')[1]})"
            logger.debug(f"* RF Coil: {rf_coil_name_and_sn_str}")

            d = pdf.infodict()
            d["Title"] = rf_coil_name_and_sn_str
            d["Author"] = "cqa"

            unique_systems = sorted(coil_sn_filtered_df["System ID"].unique())
            for mr_system_id in unique_systems:
                system_id_filtered_df = coil_sn_filtered_df[
                    coil_sn_filtered_df["System ID"] == mr_system_id
                ]
                logger.debug(f"** System ID: {mr_system_id}")

                unique_protocols = system_id_filtered_df["Protocol"].unique()
                for protocol in unique_protocols:
                    protocol_filtered_df = system_id_filtered_df[
                        system_id_filtered_df["Protocol"] == protocol
                    ]
                    logger.debug(f"*** Protocol: {protocol}")

                    # keep the elements in the same order as the Siemens report
                    unique_elements = protocol_filtered_df["Coil Element"].unique()
                    for coil_element in unique_elements:
                        element_filtered_df = protocol_filtered_df[
                            protocol_filtered_df["Coil Element"] == coil_element
                        ]
                        logger.debug(f"**** Element: {coil_element}")

                        fig, axs = plt.subplots(
                            nrows=3, figsize=(7.27, 10.69), layout="constrained"
                        )
                        fig.suptitle(
                            f"RF Coil: {rf_coil_name_and_sn_str} | System ID:{mr_system_id}\nProtocol: {protocol}\nElem: {textwrap.fill(coil_element, width=50)}"
                        )
                        axs[0].plot(
                            element_filtered_df["DateTime"],
                            element_filtered_df["SNR"],
                            "+",
                        )
                        axs[0].plot(
                            element_filtered_df["DateTime"],
                            element_filtered_df["SNR Tolerance"],
                            "-r",
                            label="SNR Tolerance",
                        )
                        axs[0].set_ylabel("Signal-to-Noise Ratio")
                        axs[0].grid()
                        axs[0].legend()
                        axs[0].set_xlabel("Date")
                        axs[0].xaxis.set_major_formatter(
                            mdates.ConciseDateFormatter(
                                axs[0].xaxis.get_major_locator()
                            )
                        )

                        axs[1].plot(
                            element_filtered_df["DateTime"],
                            element_filtered_df["Brightness"],
                            "+",
                        )
                        axs[1].set_ylabel("Brightness")
                        axs[1].grid()
                        axs[1].set_xlabel("Date")
                        axs[1].xaxis.set_major_formatter(
                            mdates.ConciseDateFormatter(
                                axs[0].xaxis.get_major_locator()
                            )
                        )

                        axs[2].plot(
                            element_filtered_df["DateTime"],
                            element_filtered_df["Transmitter Amplitude"],
                            "+",
                        )
                        axs[2].set_ylabel("Transmitter Amplitude (V)")
                        axs[2].grid()
                        axs[2].set_xlabel("Date")
                        axs[2].xaxis.set_major_formatter(
                            mdates.ConciseDateFormatter(
                                axs[0].xaxis.get_major_locator()
                            )
                        )

                        pdf.savefig(bbox_inches="tight", pad_inches=0.5)
                        plt.close()
