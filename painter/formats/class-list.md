# Painter class list format

Version: none. The file has no version line.
File: CSV, UTF-8, named `<anything>.csv`.
Student information: always. It holds names and Canvas IDs.

The students of a course and their sections, as `painter roster` writes it. Painter
uses it to sort downloaded folders by section. It is made from Canvas, so there is
seldom a reason to write one by hand.

## Columns

One header line, then one line for each student in each section. A student in two
sections has two lines. The columns are found by name, so their order doesn't
matter.

| Column | Needed to read it | Meaning |
|---|---|---|
| `Student Full Name` | no | "First Last" |
| `Student Canvas ID` | yes | the Canvas user ID |
| `Student First Name` | no | |
| `Student Last Name` | no | |
| `Instructor Last Name` | no | several are separated by "; " |
| `Section Name` | yes | as Canvas has it. Blank for a student in no section |
| `Section Canvas ID` | no | the Canvas section ID |

## Rules that are easy to miss

1. Put a value in double quotes if it contains a comma.
2. IDs are whole numbers. A spreadsheet program can turn long ones into rounded
   numbers; keep them as text.
3. Lines are sorted by last name, then first name. Painter reads them in any order.

## Example

```csv
Student Full Name,Student Canvas ID,Student First Name,Student Last Name,Instructor Last Name,Section Name,Section Canvas ID
Casey Example,884321,Casey,Example,Doe,A1-8,27440
Jordan Example,884322,Jordan,Example,Doe,A1-8,27440
Riley Example,884323,Riley,Example,Doe; Roe,B1-8,27441
```
