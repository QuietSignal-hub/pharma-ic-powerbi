# Phase 6: Row-level security and publishing

This guide takes the finished report from Power BI Desktop to the Power BI Service, proves that row-level security (RLS)
works, and produces a public link for the portfolio. Do it after the report pages in `report_spec.md` are built.

**The plan in one picture:**

| Copy | Has RLS | Where | Who sees it |
|---|---|---|---|
| `AerovantIC` (this project) | Yes: National, Regional Director, District Manager | Your Power BI workspace | You, plus anyone you assign to a role |
| `AerovantIC_Public` | No (roles removed) | *Publish to web* link | Anyone with the link (README, résumé) |

*Publish to web* cannot be used on a model that has RLS roles, which is why there are two copies. All data is public CMS
data or synthetic, so a public link exposes nothing confidential.

---

## Step 1. Test RLS in Desktop with the fictional users (10 minutes)

1. Open `powerbi\AerovantIC.pbip` and go to **Modeling → View as**.
2. Tick **Other user** and type a fictional user, then tick the role, then **OK**:

   | Other user | Role | Expected (from `qa/expected_values_rls.csv`) |
   |---|---|---|
   | `carl.cooper@aerovant.example` | Regional Director | 28 territories · Respivra TRx 1,237,897 · attainment 102.5% · share 33.8% |
   | `troy.chambers@aerovant.example` | District Manager | 11 territories · Respivra TRx 470,107 · attainment 102.7% |
   | `diane.anderson@aerovant.example` | National | 120 territories · Respivra TRx 5,586,384 · attainment 103.3% |
   | `nobody@aerovant.example` | Regional Director | **Nothing** (blank visuals): a sign-in with no mapping sees no data |

3. On every page, check the **[Viewer Scope]** card in the header and the `Territories Visible` measure. Compare the
   KPI cards with the matching row of `qa/expected_values_rls.csv` (every region and district is listed).
4. Things that are national by design and do not change with the role: `Scenario_Results` (the pre-computed scenario
   table) and the stored pay curves. Everything built on territories, reps, prescribers and payouts follows the role.
5. Click **Stop viewing**.

Take screenshots of the Executive Summary under National and under the Northeast Regional Director: they are the RLS
evidence for the README.

## Step 2. Add your own sign-in (local only)

Your real login must never reach GitHub. The model reads an optional file that is gitignored:

1. On the Windows machine, create `data\local\sec_user_access_local.csv` (create the `local` folder if needed) with:
   ```
   user_email,user_name,role,region_id,district_id
   your.signin@yourschool.edu,Your Name,Regional Director,R1,
   ```
   Use the exact address you sign in to Power BI with. To test a District Manager instead, use
   `District Manager,R1,D01`.
2. In Desktop: **Home → Refresh**. `Sec_UserAccess` now has 20 rows.
3. **View as → Other user** with your own address and the *Regional Director* role should show the Northeast numbers above.

## Step 3. Publish the RLS copy

1. **Home → Publish**, sign in with your organizational account, and choose a workspace (*My workspace* is fine).
2. When it finishes, open the report in the Service from the link Desktop shows.
3. **Refresh:** this is a one-time import. The data folder is on your PC, so the Service cannot refresh it, and the 2024
   review is a fixed snapshot that does not need to. In the workspace, open the semantic model's **Settings → Refresh**
   and leave **scheduled refresh off**. Ignore the "credentials" warning on the model; it only matters for refresh.

## Step 4. Assign roles and test in the Service

1. In the workspace, hover the **AerovantIC semantic model → ⋯ → Security**.
2. Select **Regional Director**, add your own email under *Members*, and **Save**. (Fictional users cannot be added:
   they are not real accounts. They are for *Test as role* only.)
3. On the same page: **⋯ next to Regional Director → Test as role**. The report reloads with a yellow bar
   *"Now viewing as: Regional Director"*.
4. In that bar, choose **Now viewing as → Other user**, enter `carl.cooper@aerovant.example`, and check the Northeast
   numbers. Repeat with `troy.chambers@aerovant.example` (pick *District Manager*).

**Important:** RLS does not apply to workspace **Admins, Members or Contributors**, which includes you as the owner.
Opening the report normally you will always see everything; that is expected, not a bug. *Test as role* is how owners
test. To see RLS as a real viewer, share the report (**Share**, or add someone as a workspace **Viewer**) with a second
account that is a role member. Sharing needs a Power BI Pro or Premium Per User license on both sides; check with your
university's IT if the Share button is unavailable.

Screenshot the *Test as role* view (with the yellow bar visible) for the README.

## Step 5. Publish the public copy (no RLS)

1. In Desktop, with `AerovantIC.pbip` open: **File → Save as → `AerovantIC_Public.pbix`** (a separate file, kept out of
   git).
2. In the copy: **Modeling → Manage roles** → delete the three roles → **Save**.
3. In the Data pane, right-click `Sec_UserAccess` → **Delete from model** (it holds sign-ins and is not needed publicly).
   The `[Viewer Scope]` card will show *Full access*; delete it from the header or leave it.
4. **Publish** the copy to the same workspace.
5. In the Service, open `AerovantIC_Public` → **File → Embed report → Publish to web (public)** → **Create embed code**
   → copy the **link** (not the iframe).
6. Put the link at the top of the README: `**[Open the live report](https://app.powerbi.com/view?r=...)**`.

**If you see "Contact your admin to enable embed code creation":** your university has turned off *Publish to web*.
Nothing else needs to change; use the fallback below.

## Fallback when public links are blocked

1. Take a screenshot of each of the 8 pages (Windows: **Win + Shift + S**), 1280 × 720, and save them as
   `docs/images/page_1_executive_summary.png` … `page_8_methodology.png`.
2. Record a 2–3 minute walkthrough (Windows: **Win + Alt + R** with Xbox Game Bar, or Clipchamp): the executive summary,
   drill-through to Williamsville, the bookmarks switching plans, the simulator sliders and the RLS *Test as role* view.
   Upload it as an unlisted YouTube video or to a GitHub release, and link it in the README.

## What to send back for Phase 7

- Screenshots of the 8 pages, the RLS evidence (National vs Northeast) and the *Test as role* view.
- The public link, or confirmation that *Publish to web* is blocked.
- The `AerovantIC.Report/` folder Desktop wrote when you saved the PBIP (it holds the report pages for GitHub).

## Checklist

- [ ] View as: 3 fictional roles plus an unmapped user behave as in Step 1
- [ ] Own sign-in added locally; Desktop shows the Northeast view for it
- [ ] RLS copy published; scheduled refresh off
- [ ] Your email is a member of *Regional Director* in the Service; *Test as role* checked for RD and DM
- [ ] Public copy (roles and `Sec_UserAccess` removed) published; public link created, or fallback recorded
- [ ] Screenshots saved for Phase 7
