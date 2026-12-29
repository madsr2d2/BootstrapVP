# Wishbone B4

[`requirements.toml`](requirements.toml) is what `bvp draft` wrote from 66 pages of the WISHBONE B4 specification: 44 Requirements, 16 Permissions and 21 questions.

**It is an unreviewed draft.** No human has accepted any of it, so do not verify a design against it as it is.

To read it beside the PDF, with `bvp` installed:

```sh
mkdir wishbone-demo && cd wishbone-demo
curl -fsSLO https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/examples/wishbone-b4/requirements.toml
curl -fsSLO https://cdn.opencores.org/downloads/wbspec_b4.pdf
bvp review --requirements requirements.toml
```

What you accept is saved in your copy.

## Source

The specification is *WISHBONE System-on-Chip (SoC) Interconnection Architecture for Portable IP Cores*, revision B4, by OpenCores: [wbspec_b4.pdf](https://cdn.opencores.org/downloads/wbspec_b4.pdf). Its page 3 places the specification in the public domain; its page 2 carries a copyright notice for the ebook edition, so the PDF is linked here and not copied. The Requirements are derived from it and use some of its wording; OpenCores has not reviewed or endorsed them.
