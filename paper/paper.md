---
title: 'pyICI: A Python tool for Intermittent Current Interruption analysis'
tags:
  - Python
  - electrochemistry
  - batteries
  - intermittent current interruption
  - internal resistance
  - diffusion
authors:
  - name: José J. Arroyo-Gómez
    orcid: 0000-0001-8214-0645
    affiliation: "1, 2, 3, 4"
  - name: Israel Temprano
    orcid: 0000-0001-5610-8908
    affiliation: "5, 6"
  - name: Louis F.J. Piper
    orcid: 0000-0002-3421-3210
    affiliation: "3, 4, 7"
  - name: Ashok S. Menon
    orcid: 0000-0001-8148-8615
    affiliation: "3, 4, 7"
affiliations:
  - name: 'Departamento de Almacenamiento de la Energía, Subgerencia Operativa de Energía y Movilidad, Instituto Nacional de Tecnología Industrial (INTI), Buenos Aires, Argentina'
    index: 1
  - name: 'Consejo Nacional de Investigaciones Científicas y Técnicas (CONICET), Buenos Aires, Argentina'
    index: 2
  - name: 'Warwick Manufacturing Group (WMG), University of Warwick, Coventry, UK'
    index: 3
  - name: 'The Faraday Institution, Quad One, Harwell Science and Innovation Campus, Didcot, UK'
    index: 4
  - name: 'Yusuf Hamied Department of Chemistry, Lensfield Road, Cambridge, UK'
    index: 5
  - name: 'CICA - Interdisciplinary Center for Chemistry and Biology, University of A Coruña, A Coruña, Spain'
    index: 6
  - name: 'The Hartnoll Centre for Experimental Fuel Technologies, University of Warwick, Coventry, UK'
    index: 7

date: 10 December 2026
bibliography: paper.bib
header-includes:
  - \providecommand{\citeproctext}{}
  - \providecommand{\citeproc}[2]{#2}
---

# Summary

`pyICI` is an open-source Python application for analysing Intermittent Current Interruption (ICI) measurements in battery research. It automates the processing of single- and multi-cycle data to extract internal resistance ($R$) and the diffusion resistance coefficient ($k$) from voltage relaxation during current interruptions. These parameters provide information on the resistive and solid-state mass transport behaviour of battery cells as a function of state of charge.

The software detects cycles and current interruptions, separates charge from discharge, and performs linear regression of voltage relaxation against the square root of time ($\sqrt{t}$) to calculate $R$ and $k$. Users can inspect and adjust regression windows individually for each interruption, across each cycle, or globally, while an automatic mode suggests suitable fitting windows. Fit uncertainties are propagated to the calculated parameters. In addition to ICI analysis, `pyICI` calculates voltage–capacity and incremental-capacity (dQ/dV) curves from the same measurement. All analyses are available through an interactive graphical interface and a Python API.

# Statement of need

Although ICI measurements can be performed during routine galvanostatic cycling using standard battery cyclers [@Lacey2017; @Chien2020; @Chien2023], analysing the resulting data can be laborious. A single experiment may contain hundreds of current interruptions across multiple cycles, each requiring cycle classification, interruption segmentation, selection of a suitable regression window, fitting of the voltage relaxation against $\sqrt{t}$, and uncertainty estimation. These steps are often handled using spreadsheets or custom scripts, making the analysis time-consuming and difficult to reproduce. Moreover, when results are processed in batches, individual fits with poor linearity can go unnoticed.

`pyICI` addresses these challenges through an open-source application that combines automated processing with visual inspection and user control. Each interruption can be examined individually, and regression windows can be adjusted for individual interruptions, entire cycles, or the complete dataset. The software displays the coefficient of determination ($R^2$) for each fit and tracks its evolution across cycles, while propagating regression uncertainties to the calculated $R$ and $k$ parameters. By making these steps accessible through a graphical interface and a Python API, `pyICI` provides a reproducible workflow for analysing ICI measurements without requiring users to develop their own scripts.

# State of the field

Several open-source packages support battery data analysis, although they address different aspects of the workflow. `cellpy` [@Wind2024] provides tools for reading, processing and analysing battery cycler data, including incremental capacity analysis, but does not provide a dedicated workflow for ICI regression. `impedance.py` [@Murbach2020] focuses on electrochemical impedance spectroscopy and equivalent-circuit fitting. `PyProBE` [@Holland2025] supports the analysis of battery pulse tests, including the calculation of DC resistance, but does not implement the $\sqrt{t}$ regression used to extract the ICI parameters $R$ and $k$.

ICI-specific analysis has also been implemented through custom scripts. The literature describing the development and application of the technique provides examples and supporting analysis code, including the R scripts associated with @Chien2023 [@Lacey2017; @Chien2021data]. Although these resources make the method accessible, adapting the scripts to other datasets and workflows requires programming knowledge and additional implementation work.

The closest related implementation is `ICI Studio` [@ici_studio], an open-source, browser-based application developed by Matthew Lacey. It builds on his earlier R implementation of the ICI method and provides an end-to-end workflow for processing cycler data, calculating $R$ and $k$, and visualising the results. Both `ICI Studio` and `pyICI` offer interactive regression diagnostics and automated fitting-window selection. However, they differ in how regression windows are controlled: `ICI Studio` estimates a common window for the dataset, whereas `pyICI` allows users to define windows independently for individual interruptions, cycles or files. In addition, `pyICI` provides a Python API, enabling its analysis functions to be integrated into external scripts and notebooks. Results obtained with both tools have been compared using the same experimental dataset, showing consistent values for $R$ and $k$, as well as comparable incremental-capacity ($dQ/dV$) curves.

`pyICI` was therefore developed as a complementary tool rather than as a replacement for existing ICI software. Its contribution is the combination of per-interruption regression control, an interactive graphical interface and a Python API within a single application. These features address workflows in which fitting conditions need to be adapted locally across a measurement and the analysis must remain accessible for subsequent scripted processing.


# Software design

**Independent analysis workflows.** Figure 1 illustrates the workflow implemented in `pyICI`. After loading the input file and identifying individual cycles, the software provides independent workflows for capacity, incremental-capacity (dQ/dV) and ICI analysis. This separation allows users to perform each analysis without running the others. Charge and discharge are processed separately to preserve the distinction between the two cycling directions.

**Control of the regression window.** The region of voltage relaxation that is approximately linear with $\sqrt{t}$ can vary between interruptions, particularly across different states of charge. A single fitting window may therefore be unsuitable for all interruptions in a dataset. `pyICI` allows users to adjust the window for individual interruptions, entire cycles or the complete dataset, with more specific settings taking precedence over broader ones. The selected window and number of fitted points are retained in the exported results, allowing individual fitting decisions to be traced. An automatic mode also suggests a fitting window for each interruption by evaluating candidate windows using regression uncertainty, adjusted $R^2$ and residual-curvature criteria. Suggestions that do not meet the selection criteria are flagged for user inspection.

**Analysis independent of the graphical interface.** The numerical routines are implemented separately from the graphical user interface (GUI). The GUI handles data visualisation, parameter adjustment and inspection of individual fits, while the same analysis routines can also be accessed through Python. This design avoids maintaining separate implementations for interactive and scripted analyses and allows both workflows to use the same computational methods.

**Input formats and implementation.** `pyICI` is a desktop application implemented in Python. Numerical operations rely on NumPy [@Harris2020] and pandas [@McKinney2010], plotting is handled by Matplotlib [@Hunter2007], and the GUI uses `customtkinter` alongside Python's standard `tkinter` library. Input data are provided as tab- or comma-separated text files containing time, voltage and current, with an optional cycle-number column. Although this requires exporting data from the battery cycler, it avoids dependence on manufacturer-specific file formats.

**Additional analysis from the same measurement.** The dQ/dV analysis uses the constant-current portions of the cycling data, which are not used to calculate $R$ and $k$. This provides complementary information from the same experiment without requiring a separate measurement. `pyICI` implements two approaches: a pulse-average method, which calculates differential capacity from the charge passed between consecutive interruptions, and the LEAN method [@Feng2020], adapted here for ICI data. Providing both methods allows users to examine incremental-capacity features using different approaches to numerical differentiation and smoothing.

![Overview of the `pyICI` workflow. Galvanostatic cycling data are loaded from a text file (a) and can be processed through independent capacity (b) and dQ/dV (c) analyses, or through the ICI workflow (d–f). The latter includes pulse verification (d), regression of voltage relaxation against the square root of time and fit-quality assessment (e), and calculation and visualization of the resulting $R$ and $k$ parameters as a function of cell voltage (f). The data were collected from a graphite–NMC ($\mathrm{LiNi}_x\mathrm{Mn}_y\mathrm{Co}_z\mathrm{O}_2$) Li-ion single-layer pouch cell similar to that used in @Pandey2026, cycled between 2.5 and 4.4 V. The fast cycling rate (C/3) makes the values of $k$ unreliable, so the figure is for illustration only.\label{fig:1}](figure1.pdf)

# Research impact statement

An earlier version of the code underlying `pyICI` was used to extract internal resistance parameters from ICI measurements in a previous research publication [@Pandey2026]. The current software consolidates and extends that implementation into a documented and publicly distributed tool, making the analysis workflow available to other researchers through a graphical interface and a Python package.

The development of `pyICI` has also benefited from feedback received through its public issue tracker, which led to improvements in installation instructions, dependency management and automated testing. The software is distributed through PyPI, and its core functionality is covered by an automated test suite that runs continuously on Python 3.9–3.13, including scheduled checks for potential dependency-related issues. Each GitHub release is also archived on Zenodo with a version-specific DOI, supporting the identification and citation of individual software versions. The repository includes example datasets and a step-by-step tutorial to facilitate reuse of the analysis workflow.

# AI usage disclosure

Generative AI tools were used in the development of the software, its documentation and this paper.

**Claude (Anthropic)** was used through the claude.ai interface. The model versions used during the earlier stages were not recorded. The most recent software development work used Claude Opus 5.5, while Claude Sonnet 5 was used to revise parts of this paper.

**ChatGPT (OpenAI, GPT-6)** was used to assist with manuscript development, including drafting, critical review, restructuring and language editing.

- **Software:** Claude was used to convert the original Jupyter notebook into Python modules, generate and refactor code for the analysis routines and graphical interface, and write automated tests and continuous-integration workflows.
- **Documentation:** Claude was used to draft and edit the README, tutorial and changelog.
- **Paper:** Claude was used to draft and edit text and to check the manuscript against the code and bibliographic records. ChatGPT was used to assist with manuscript development, critical review, restructuring and language editing.

The authors defined the analysis methodology and made the primary architectural and design decisions. All AI-assisted code and text were reviewed and modified where necessary by the authors. Software correctness was evaluated through automated tests, including known-answer tests using the example datasets, and manual testing of the application. The authors take full responsibility for the software, its scientific implementation and the final manuscript.

# Acknowledgements

This work was supported by the Faraday Institution's Visiting Research Fellowship scheme. L.F.J.P and A.S.M are grateful for the support from the Hartnoll Centre for Experimental Fuel Technologies. Dr Ferran Brosa Planella (University of Warwick) is also acknowledged for the help and guidance received. Mr Art Cleary, a Faraday Institution FUSE intern at WMG (2023), is also acknowledged for their initial work on Python-based ICI analysis. JJAG is a permanent research fellow of CONICET.

# References
