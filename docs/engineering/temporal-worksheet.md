# Temporal curation worksheet (#268)

> **Not law. Leads only.** This worksheet comes from the Pakistan Code PDFs already in the corpus (`dumps/2026-11-28-4`). It doesn't add a curation file, and nothing here is loaded. Before any of it goes into `services/ai/temporal/<act>.yaml`, a team member must check every lead against the amending act's own text, as the curation guide says (`docs/engineering/temporal-curation.md`, PRD §10.2).

## How to read it

- **Current text** is the section as the corpus holds it today, with Pakistan Code's amendment marks left in. A mark like `4[ ... ]` means footnote 4 on that page explains the change.
- **Footnote leads** are the footnotes on the page(s) where the section sits, filtered to the numbers its marks use. Footnotes are numbered per page, and a page can carry another section's notes, so match each mark to its footnote by hand.
- **What the corpus can't give:**
  - The **text before** each amendment. You need the amending act, or an older edition of the code.
  - The **commencement date**. A footnote names the act, not the date it took effect.
  - The **amending act's URL**.

  These are exactly the fields the curation file needs.
- Once a section is curated, write two dev questions for it in `eval/testset/dev.jsonl` with `as_of` set: one dated before the amendment and one after (FR-TEMP-5). Four checked sections give the 8 questions #268 asks for.

## Suggested first four

These have one clear, recent amendment, a well-known before/after, and a gold section the test set already uses or could use:

| Section | Lead | Why it makes a good as-of question |
|---|---|---|
| PPC 489F | inserted by Ord. 85 of 2002 | Before 2002 there is no s. 489F (`not_in_force` / `before_coverage`). After, the cheque offence is in force. |
| CrPC 497 | provisos added by Act VIII of 2011 | The statutory-delay bail proviso and the women's proviso, before and after 2011. |
| CrPC 154 | women's provisos added by Act XLIV of 2016 | Recording an FIR from a woman, before and after 2016. |
| PPC 376 | Act XLIV of 2016 and Act LVI of 2021 | Two amendments, so three versions: a good test of the version boundaries. |

The remaining candidates (PPC 34, 302, 324; CrPC 22A; CPC 12, 115; Limitation 5) follow, for when the team wants to reach the PRD's 20-40 sections.


## PPC s. 34

- **Source:** Pakistan Penal Code (PPC),1860 (Under Review), page(s) 36 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lo-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[
- **Footnote leads:**
- page 36, footnote 1: Subs. by the Indian Penal Code Amdt. Act, 1870 (27 of 1870), s. 1, for the original section.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
1[34. Acts done by several persons in furtherance of common intention. When a criminal
act is done by several persons, in furtherance of the common intention of all, each of such persons is
liable for that act in the same manner as if it were done by him alone.]
```

</details>

## PPC s. 302

- **Source:** Pakistan Penal Code (PPC),1860 (Under Review), page(s) 106, 107 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lo-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 2[
- **Footnote leads:**
- page 106, footnote 1: Ins. by Act 1 of 2005, s. 2.
- page 106, footnote 2: Subs. by Act XLIII of 2016, s.3.
- page 107, footnote 1: Subs. by Act XLIII of 2016, s.3.
- page 107, footnote 2: Added by Act I of 05,s.4.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
302.
Punishment of qatl-i-amd. Whoever commits qatl-e-amd shall, subject to the
provisions of this Chapter be__
(a)
punished with death as qisas;
(b)
punished with death for imprisonment for life as ta'zir having regard to the facts
and circumstances of the case, if the proof in either of the forms specified in
section 304 is not available; or
(c)
punished with imprisonment of either description for a term which may extend
to twenty-five years, where according to the Injunctions of Islam the
punishment of qisas is not applicable 2[:]
1[Provided that nothing in clause (c) shall apply where the principle of fasad-fil-arz is attracted
and in such cases only clause (a) or clause (b) shall apply.]
```

</details>

## PPC s. 324

- **Source:** Pakistan Penal Code (PPC),1860 (Under Review), page(s) 112, 118 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lo-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[
- **Footnote leads:**
- page 112, footnote 1: Ins. by Act I of 2005, s. 10.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
324.
Attempt to commit qatl-i-amd.__ Whoever does any act with such intention or
knowledge, and under such circumstances, that, if he by that act caused qatl, he would be guilty of
qatl-i-amd, shall be punished with imprisonment for either description for a term which may extend to
ten year 1[but shall not be less than five years if the offence has been committed in the name or on the
pretext of honour] and shall also be liable to fine, and, if hurt is caused to any person by such act, the
offender shall, in addition to the imprisonment and fine as aforesaid, be liable to the punishment
provided for the hurt caused:
Provided that, where the punishment for the hurt is qisas which is not executable, the offender
shall be liable to arsh and may also be punished with imprisonment of either description for a term
which may extend to seven years.
```

</details>

## PPC s. 376

- **Source:** Pakistan Penal Code (PPC),1860 (Under Review), page(s) 134 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lo-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 2[, 3[
- **Footnote leads:**
- page 134, footnote 1: Ins. by Act LVI of 2021,ss.3 & 4.
- page 134, footnote 2: Omitted. by Act LVI of 2021, s.4.
- page 134, footnote 3: Ins. by Act XLIV of 2016, ss.5 and 6.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
376.
Punishment for rape.__ (1) Whoever commits rape shall be punished with death or
imprisonment of either description for a term which shall not be less than ten years or more than
twenty-five years 1[or for imprisonment for the remainder period of his natural life] and shall also be
liable to fine.
3[(1A) Whoever commits an offence punishable under sub-section (1) or sub-section (2) or
section 377 or section 377B and in the course of such commission causes any hurt punishable as an
offence under section 333, section 335, clauses (iv), (v) and (vi) of sub-section (3) of section 337,
section 337C, clauses (v) and (vi) of section 337F shall be punished with death or imprisonment for
life and fine.]
(2)
2[*
*
*
*
*
*
*]]
3[(3) Whoever commits rape of a minor or a person with mental or physical disability shall be
punished with death or imprisonment for life and fine.
(4) Whoever being a public servant including a police officer, medical officer or jailor, taking
advantage of his official position, commits rape shall be punished with death or imprisonment for life
and fine.]
```

</details>

## PPC s. 489F

- **Source:** Pakistan Penal Code (PPC),1860 (Under Review), page(s) 169 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lo-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 4[
- **Footnote leads:**
- page 169, footnote 4: Ins. by Ord. 85 of 2002, s.2.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
4[489F. Dishonestly issuing a cheque.__ Whoever dishonestly issues a cheque towards
re-payment of a loan or fulfillment of an obligation which is dishonoured on presentation, shall be
punishable with imprisonment which may extend to three years, or with fine, or with both, unless he
can establish, for which the burden of proof shall rest on him, that he had made arrangements with his
bank to ensure that the cheque would be honoured and that the bank was at fault in not honouring the
cheque.]
```

</details>

## CrPC s. 22A

- **Source:** Code of Criminal Procedure (CrPC), 1898 (Under Review), page(s) 34, 35 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lp-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[
- **Footnote leads:**
- page 34, footnote 1: Subs. by the Law Reforms Ordinance, 1972 (XII of 1972), s. 2 and Sch., for section 22, which has previously been amended by various enactments.
- page 35, footnote 1: Added & subs. by Ord. No. CXXXI of 2002, s. 2.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
22A. Powers of Justices of the Peace.__ (1) A Justice of the Peace for any local area shall,
for the purpose of making an arrest, have within such area all the powers of a police-officer referred
to in section 54 and of an officer in charge of a police-station referred to in section 55. (2)
A Justice of the Peace making an arrest in exercise of any powers under sub-section
(1) shall, forthwith, take or cause to be taken the person arrested before the officer incharge of the
nearest police-station and furnish such officer with a report as to the circumstances of the arrest and
such officer shall thereupon re-arrest the person. (3)
A Justice of the Peace for any local area shall have powers, within such area, to call
upon any member of the police force on duty to aid him__
(a)
in taking or preventing the escape of any person who has participated in the
commission of any cognizable offence or against whom a reasonable
complaint has been made or credible information has been received or a
reasonable suspicion exists of his having so participated; and
(b)
in the prevention of crime in general and, in particular, in the prevention of a
breach of the peace or a disturbance of the public tranquillity. (4)
Where a member of the police force on duty has been called upon to render aid under
sub-section (3), such call shall be deemed to have been made by a competent authority. (5)
A Justice of the Peace for any local area may, in accordance with such rules as may be
made by the Provincial Government,__
(a)
issue a certificate as to the identity of any person residing within such area, or
(b)
verify any document brought before him by any such person, or
(c)
attest any such document required by or under any law for the time being in
force to be attested by a Magistrate,
and until the contrary is proved, any certificate so issued shall be presumed to be correct and
any document so verified shall be deemed to be duly verified, and any document so attested shall be
deemed to have been as fully attested as if he had been a Magistrate. Enforced in the Punjab w.e.f 20-12-82, see, Punjab Govt. Notification No. O.S. D(C)- Home1-10-82 dated 12.12.82. Enforced in Sind w.e.f. 21-12-80, see, Sind Govt.
Notification No. VII (488) S.O.J/79, dated 21-12-80, Sind Gazette of 1980, Ext., Pt. I, p. 945-A,
section 22, clauses (a), (b) and (c) of sub-section 5 of section 22 and clauses (a) and (b) of section 22-B have been enforced. Enforced in Baluchistan w.e.f 1-2-83, see the Baluchistan Gazette, dated 6-2-83, Pt. I. p.2. Section 22, clauses (a), (b) and (c) of sub-section 5 of session
22-A and clauses (a) and (b) of section 22-B have been enforced. 1[(6)
An ex-officio Justice of the Peace may issue appropriate directions to the police
authorities concerned on a complaint regarding-
(i)
non­registration of a criminal case;
(ii)
transfer of investigation from one police officer to another; and
(iii)
neglect, failure or excess committed by a police authority in relation to its
functions and duties.]
```

</details>

## CrPC s. 154

- **Source:** Code of Criminal Procedure (CrPC), 1898 (Under Review), page(s) 79 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lp-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 2[
- **Footnote leads:**
- page 79, footnote 1: Subs. by A.O., 1937, for “L.G.”.
- page 79, footnote 2: Added by Act No. XLIV of 2016, s. 8.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
154.
Information in cognizable cases. Every information relating to the commission of a
cognizable offence if given orally to an officer in charge of a police-station, shall be reduced to
writing by him or under his direction, and be read over to the informant ; and every such information,
whether given in writing or reduced to writing as aforesaid, shall be signed by the person giving it,
and the substance thereof shall be entered in a book to be kept by such officer in such form as the
1[Provincial Government] may prescribe in this behalf 2[:]
2[Provided that if the information is given by the woman against whom an offence under
section 336B, section 354, section 354A, section 376 or section 509 of the Pakistan Penal Code,
1860 (Act XLV of 1860) is alleged to have been committed or attempted, than such information shall
be recorded by an investigating officer in presence of a female police officer or a female family
member or any other person with consent of the complainant, as the case may be:
Provided further that if the information, given by the woman against whom an offence under
section 336B, section 354, section 354A, section 376 or section 509 of the Pakistan Penal Code,
1860 (Act XLV of 1860) is alleged to have been committed or attempted, is distressed such
information shall be recorded by an investigating officer at residence of the complainant or at a
convenient place of the complainant's choice in presence of a police officer or family member or
any other person with consent of the complainant, as the case may be.]
```

</details>

## CrPC s. 497

- **Source:** Code of Criminal Procedure (CrPC), 1898 (Under Review), page(s) 22, 167, 168 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apaUY2Npa5lp-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 2[, 3[, 4[, 5[, 7[, 8[
- **Footnote leads:**
- page 167, footnote 1: Proviso ins. by the Code of Criminal Procedure (Amdt.) Act, 1923 (XVIII of 1923), s. 135.
- page 167, footnote 2: Subs. ibid., s. 136, for “the offence of which he is accused”.
- page 167, footnote 3: Subs. by the Criminal Procedure (Amdt.) Act, 1974 (XXV of 1974), s.2 and Sch., for “transportation for life”.
- page 167, footnote 4: Proviso and sub-sections (3) and (4) ins. by Act XVIII of 1923, s. 135.
- page 167, footnote 5: Ins., omitted and added by the Act VIII of 2011, s. 3. (for further clarity on the provisos of sub-section (1) of section 497, the original source i.e. the
- page 167, footnote 7: Subs. by Act XVIII of 1923, s. 135 for “such offence”.
- page 167, footnote 8: Sub-sections (3) and (4) ins. ibid.) s. 135.
- page 168, footnote 1: Subs. by Act No. XVIII of 1923, s. 136.
- page 168, footnote 2: Ins. by Act No. XIII of 1976, s. 4 (w.e.f. 15-4-1976).
- **Note printed under the section:** Gazette Notifications of Act No. XVIII of 1923, Law Reforms Ordinance (XII of 1972), Act No. XXV of 1974, Ordinance No. LXXI of 1979, Ordinance No. 1983, Act No. XIX of 1994, Ordinance No. LIV of 2001 and Act No. VIII of 2011 may be perused in the chronological sequence.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
497.
When bail may be taken in case of non-bailable offence.__ (1) When any person
accused of any non-bailable offence is arrested or detained without warrant by an officer in charge of
a police station, or appears or is brought before a Court, he may be released on bail, but he shall not
be so released if there appear reasonable grounds for believing that he has been guilty of 2[an
offence punishable with death or 3[imprisonment for life or imprisonment for ten years]]:
4[Provided that the Court may direct that any person under the age of sixteen years 5[or any
woman] or any sick or infirm person accused of such an offence be released on bail [:]6]
5[Provided further that the Court shall, except where it is of the opinion that the delay in the
trial of the accused has been occasioned by an act or omission of the accused or any other person
acting on his behalf, direct that any person shall be released on bail—
(a)
Who, being accused of any offence not punishable with death, has been
detained for such offence for a continuous period exceeding one year or in
case of a woman exceeding six months and whose trial for such offence has
not concluded; or
(b)
Who, being accused of an offence punishable with death, has been detained
for such offence for a continuous period exceeding two years and in case of
woman exceeding one year and whose trial for such offence has not
concluded:
Provided further that the provisions of the foregoing proviso shall not apply to a previously
convicted offender for an offence punishable with death or imprisonment for life or to a person who,
in the opinion of the court, is a hardened, desperate or dangerous criminal or is accused of an act of
terrorism punishable with death or imprisonment for life.].
(2)
If it appears to such officer or Court at any stage of the investigation, inquiry or trial,
as the case may be, that there are not reasonable grounds for believing that the accused has
committed 7[a non-bailable offence], but that there are sufficient grounds for further inquiry into his
guilt, the accused shall, pending such inquiry, be released on bail, or, at the discretion of such
officer or Court, on the execution by him of a bond without sureties for his appearance as hereinafter
provided.
8[(3)
An officer or a Court releasing any person on bail under sub-section (1) or sub-section
(2) shall record in writing his or its reasons for so doing.
Gazette Notifications of Act No. XVIII of 1923, Law Reforms Ordinance (XII of 1972), Act No. XXV of 1974, Ordinance No. LXXI of 1979,
Ordinance No. 1983, Act No. XIX of 1994, Ordinance No. LIV of 2001 and Act No. VIII of 2011 may be perused in the chronological sequence.
(4)
If, at any time after the conclusion of the trial of a person accused of a non-bailable
offence and before Judgment is delivered, the Court is of opinion that there are reasonable grounds
for believing that the accused is not guilty of any such offence, it shall release the accused, if he is in
custody on the execution by him of a bond without sureties for his appearance to hear judgment
delivered.]
1[(5)
A High Court or Court of Session and, in the case of a person released by itself, any
other Court may cause any person who has been released under this section to be arrested and may
commit him to custody.]
```

</details>

## CPC s. 12

- **Source:** Code of Civil Procedure (CPC) , 1908 (Under Review), page(s) 15, 16 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apeb-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 6[
- **Footnote leads:**
- page 15, footnote 1: Subs. by the Central laws (Statute Reform) Ordinance, No. XXI of 1960, s. 3 and 2nd Sch. (with effect from the 14th October, 1955).
- page 15, footnote 6: S.12 was renumbered as sub-section (1) of that section by the Code of Civil Procedure (Amdt.) Ordinance, No. X of 1980, s. 2
- page 16, footnote 1: Sub-section (2) added by the Code of Civil Procedure (Amdt.) Ordinance, No. X of 1980, s.2.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
6[12. Bar to further suit.__ (1)] Where a plaintiff is precluded by rules from instituting a
further suit in respect of any particular cause of action, he shall not be entitled to institute a suit in
respect of such cause of action in any Court to which this Code applies.
6S.12 was renumbered as sub-section (1) of that section by the Code of Civil Procedure (Amdt.) Ordinance, No. X of 1980, s. 2
1[(2) Where a person challenges the validity of a judgment, decree or order on the plea of fraud,
mis-representation or want of jurisdiction, he shall seek his remedy by making an application to the
Court which passed the final judgment, decree or order and not by a separate suit.]
```

</details>

## CPC s. 115

- **Source:** Code of Civil Procedure (CPC) , 1908 (Under Review), page(s) 48, 49 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apeb-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[
- **Footnote leads:**
- page 48, footnote 1: Subs. by Act No. XIX of 2023, s. 13-14.
- page 49, footnote 1: Omitted by the Central Laws (Statute Reform) Ordinance, No. XXI of 1960, s.3 and 2nd Sch. (with effect from the 14th October,1955).
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
1[115. Revision.__ (1) A High Court may call for the record of any case which has been decided by
any Court subordinate to that High Court and in which no appeal lies thereto, and if such subordinate Court
appears__
(a)
to have exercised a jurisdiction not vested in it by law; or
(b)
to have failed to exercise a jurisdiction so vested; or
(c)
to have acted in the exercise of its jurisdiction illegally or with material irregularity,
the High Court may make such order in the case as it thinks fit:
Provided that where a person makes an application under this sub-section, he shall, in support of
such application, furnish copies of the pleadings, documents and order of the subordinate Court and the
High Court shall, except for reasons to be recorded, dispose of such application without calling for the
record of the subordinate Court:
Provided further that such application shall be made within ninety days of the decision of the
subordinate Court which shall provide a copy of such decision within three days thereof and the High Court
shall dispose of such application within six months.
(2) A District Court may exercise the powers conferred on the High Court by sub-section (1) in
respect of any case decided by a Court subordinate to that District Court in which no appeal lies and the
amount or value of the subject-matter whereof does not exceed the limits of the appellate jurisdiction of
the District Court.
(3) If an application under sub-section (1) in respect of a case within the competence of the District
Court has been made either to the High Court or the District Court, no further such application shall be
made to either of them.
(4) No proceedings in revision shall be entertained by the High Court against an order made under
sub-section (2) by the District Court.]
PART IX
SPECIAL PROVISION RELATING TO 1[* *] HIGH COURTS
```

</details>

## LA s. 5

- **Source:** Limitation Act, 1908, page(s) 5 of the Pakistan Code PDF (https://pakistancode.gov.pk/english/UY2FqaJw1-apaUY2Fqa-apab-sg-jjjjjjjjjjjjj)
- **Amendment marks in the text:** 1[, 2[
- **Footnote leads:**
- page 5, footnote 1: Ins. by the Limitation (Amdt.) Ordinance, 1962 (43 of 1962), s. 2.
- page 5, footnote 2: Subs. by the Indian Limitation (Amdt.) Act, 1922 (10 of 1922), s. 2, for “by any enactment or rule”.
- **To curate:** the text before each change, each commencement date, and the amending acts' URLs.

<details><summary>Current text (corpus)</summary>

```text
5.
Extension of period in certain cases. Any appeal or application for 1[a revision or] a
review of judgment or for leave to appeal or any other application to which this section may be made
applicable 2[by or under any enactment] for the time being in force may be admitted after the period
of limitation prescribed therefor, when the appellant or applicant satisfies the Court that he had
sufficient cause for not preferring the appeal or making the application within such period.
Explanation.
The fact that the appellant or applicant was misled by any order, practice or
judgment of the High Court in ascertaining or computing the prescribed period of limitation may be
sufficient cause within the meaning of this section.
3*
*
*
*
*
*
*
```

</details>
