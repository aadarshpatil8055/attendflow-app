        st.button(
            "Active Class",
            key="slot2_select_active_btn",
            on_click=_select_active_class_slot2,
            use_container_width=True,
        )

      chosen_ids = list(st.session_state.get(notice_sel_key) or [])
      for cid in chosen_ids:
        c_obj = classes_map.get(cid)
        if not isinstance(c_obj, dict):
          continue
        for s_item in c_obj.get("students") or []:
          if isinstance(s_item, dict):
            target_pairs.append((c_obj, s_item))
      scope_label = (
          f"Class Notice ({len(chosen_ids)} class(es), {len(target_pairs)}"
          " student(s))"
      )

    inc_parent_chk = st.checkbox(
        "Also send separate Parent Message ('Dear Parent of {name}') to"
        " selected recipient(s)",
        value=bool(st.session_state.include_parent_in_personal),
        key="slot2_include_parent_chk",
    )
    if inc_parent_chk != st.session_state.include_parent_in_personal:
      st.session_state.include_parent_in_personal = inc_parent_chk
      st.rerun()

    preset_choice = st.selectbox(
        "Message Preset",
        options=list(PERSONAL_PRESETS.keys()),
        key="slot2_preset_select",
    )
    preset_obj = PERSONAL_PRESETS[preset_choice]

    st.caption(
        "Edit the **Student Message** and **Parent Message** independently"
        " below. Available placeholders: `{name}`, `{class_name}`, `{roll_no}`,"
        " `{date}`."
    )

    msg_col_s, msg_col_p = st.columns(2, gap="large")
    with msg_col_s:
      st.markdown("#### Student Message (`Dear {name}`)")
      stud_p_subj = st.text_input(
          "Student Email Subject",
          value=preset_obj["student_subject"],
          key=f"slot2_stud_subj_{preset_choice}",
      )
      stud_p_body = st.text_area(
          "Student Email Body",
          value=preset_obj["student_body"],
          height=175,
          key=f"slot2_stud_body_{preset_choice}",
      )

    with msg_col_p:
      st.markdown("#### Parent Message (`Dear Parent of {name}`)")
      par_p_subj = st.text_input(
          "Parent Email Subject",
          value=preset_obj["parent_subject"],
          key=f"slot2_par_subj_{preset_choice}",
          disabled=not st.session_state.include_parent_in_personal,
      )
      par_p_body = st.text_area(
          "Parent Email Body",
          value=preset_obj["parent_body"],
          height=175,
          key=f"slot2_par_body_{preset_choice}",
          disabled=not st.session_state.include_parent_in_personal,
      )

    if target_pairs:
      prev_cls, prev_st = target_pairs[0]
      prev_rep = {
          "name": str(prev_st.get("name", "Student")).strip(),
          "class_name": str(prev_cls.get("name", "Class")).strip(),
          "roll_no": str(prev_st.get("roll_no", "101")).strip(),
          "date": today_ist_str,
      }
      with st.expander(
          f"Preview Message for {prev_rep['name']} ({prev_rep['class_name']})",
          expanded=False,
      ):
        pv1, pv2 = st.columns(2, gap="large")
        with pv1:
          st.markdown("**Student Message Preview:**")
          r_ss = stud_p_subj
          r_sb = stud_p_body
          for k, v in prev_rep.items():
            r_ss = r_ss.replace(f"{{{k}}}", v)
            r_sb = r_sb.replace(f"{{{k}}}", v)
          st.markdown(f"*Subject:* {r_ss}")
          st.text(r_sb)
        with pv2:
          st.markdown("**Parent Message Preview:**")
          if st.session_state.include_parent_in_personal:
            r_ps = par_p_subj
            r_pb = par_p_body
            for k, v in prev_rep.items():
              r_ps = r_ps.replace(f"{{{k}}}", v)
              r_pb = r_pb.replace(f"{{{k}}}", v)
            st.markdown(f"*Subject:* {r_ps}")
            st.text(r_pb)
          else:
            st.caption(
                "Parent message toggle is off. Enable it above to send a"
                " separate parent message."
            )

    if st.button(
        "Send Personal / Class Email",
        type="primary",
        key="slot2_send_btn",
        disabled=(len(target_pairs) == 0 or not stud_p_body.strip()),
        use_container_width=True,
    ):
      with st.spinner("Sending separate Student & Parent emails..."):
        ok, fail, send_errs = send_personal_notification_emails(
            student_subject=stud_p_subj,
            student_body=stud_p_body,
            parent_subject=par_p_subj,
            parent_body=par_p_body,
            target_pairs=target_pairs,
            include_parent=bool(st.session_state.include_parent_in_personal),
            trigger_label=scope_label,
        )
      st.session_state.last_banner_msg = (
          f"{scope_label}: Sent {ok} email(s), {fail} failed."
      )
      st.success(f"Sent {ok} email(s), {fail} failed.")
      for err in send_errs[:5]:
        st.error(err)

# ------------------------------------------
# SLOT 03: SCHEDULED REMINDERS (IST DATE & TIME)
# ------------------------------------------
elif st.session_state.current_view == "slot_6":
  classes_map: dict[str, dict] = st.session_state.classes
  all_class_ids = list(classes_map.keys())
  now_ist = ist_now()
  today_ist = now_ist.date()

  with st.container(border=True):
    st.subheader("Schedule New Reminder (IST Date & Exact Time)")
    st.caption(
        "Choose **Specific Class(es)** or **Total Classes (All Classes)** and"
        " set both the **Reminder Date** and **Reminder Time (IST)**."
        " Reminder emails go to the **Teacher** and **Students** only when"
        " that IST date and time arrives."
    )

    rem_title = st.text_input(
        "Reminder Title",
        placeholder="e.g., Lab Manual Submission & Attendance Check",
        key="rem_new_title",
    )

    scope_choice = st.radio(
        "Target Classes",
        options=["Specific Class(es)", "Total Classes (All Classes)"],
        horizontal=True,
        key="rem_new_scope",
    )

    selected_rem_cids: list[str] = []
    if scope_choice == "Specific Class(es)":
      selected_rem_cids = st.multiselect(
          "Select Class(es)",
          options=all_class_ids,
          default=[active_cls["id"]] if active_cls["id"] in all_class_ids else [],
          format_func=lambda cid: (
              f"{classes_map[cid]['name']}"
              f" ({len(classes_map[cid].get('students') or [])} students)"
          ),
          key="rem_new_class_ids",
      )
    else:
      st.info(
          f"Will target **Total Classes ({len(all_class_ids)} class(es))**:"
          f" {', '.join(classes_map[c]['name'] for c in all_class_ids)}."
      )

    dt_col1, dt_col2 = st.columns(2)
    with dt_col1:
      rem_date_val = st.date_input(
          "Reminder Date (IST)",
          value=today_ist,
          min_value=date(2020, 1, 1),
          key="rem_new_date",
      )
    with dt_col2:
      default_hh = min(23, (now_ist.hour + 1) % 24)
      rem_time_val = st.time_input(
          "Reminder Time (IST — HH:MM)",
          value=time(default_hh, 0),
          key="rem_new_time",
      )

    rem_stud_subj = st.text_input(
        "Student Reminder Email Subject",
        value="Reminder: {title} ({reminder_date} {reminder_time} IST)",
        key="rem_new_stud_subj",
    )
    rem_stud_body = st.text_area(
        "Student Reminder Email Body",
        value=(
            "Dear {name},\n\nThis is a reminder for {class_name} (Roll No:"
            " {roll_no}) regarding {title} scheduled on {reminder_date} at"
            " {reminder_time} IST.\n\nRegards,\nClass Teacher"
        ),
        height=130,
        key="rem_new_stud_body",
    )
    rem_teach_subj = st.text_input(
        "Teacher Notification Email Subject",
        value="Teacher Reminder Due: {title} ({reminder_date} {reminder_time} IST)",
        key="rem_new_teach_subj",
    )
    rem_teach_body = st.text_area(
        "Teacher Notification Email Body",
        value=(
            "Hello Teacher,\n\nYour scheduled reminder '{title}' for"
            " {classes_summary} is now due ({reminder_date} {reminder_time}"
            " IST).\nReminder emails were sent to {student_count}"
            " student(s).\n\nRegards,\nAttendFlow Studio"
        ),
        height=120,
        key="rem_new_teach_body",
    )

    if st.button(
        "Save Scheduled Reminder",
        type="primary",
        key="rem_save_btn",
        use_container_width=True,
    ):
      clean_title = rem_title.strip()
      if not clean_title:
        st.warning("Please enter a Reminder Title.")
      elif scope_choice == "Specific Class(es)" and not selected_rem_cids:
        st.warning("Please select at least one class or choose Total Classes.")
      else:
        date_str = rem_date_val.strftime("%Y-%m-%d")
        time_str = rem_time_val.strftime("%H:%M")
        target_dt = parse_reminder_datetime_ist(date_str, time_str)
        is_already_due = target_dt is not None and target_dt <= ist_now()

        new_rem = {
            "id": f"rem_{int(ist_now().timestamp() * 1000)}",
            "title": clean_title,
            "scope_mode": scope_choice,
            "class_ids": (
                list(all_class_ids)
                if scope_choice == "Total Classes (All Classes)"
                else list(selected_rem_cids)
            ),
            "reminder_date": date_str,
            "reminder_time": time_str,
            "student_subject": rem_stud_subj,
            "student_body": rem_stud_body,
            "teacher_subject": rem_teach_subj,
            "teacher_body": rem_teach_body,
            "status": "Scheduled",
            "created_at": ist_now().strftime("%Y-%m-%d %H:%M IST"),
            "sent_at": "",
            "last_result": "",
        }
        st.session_state.scheduled_reminders.insert(0, new_rem)
        save_persistent_data()

        if is_already_due:
          st.info(
              f"Saved reminder '{clean_title}' for {date_str} {time_str} IST"
              " (this timestamp has already arrived). Checking & dispatching"
              " now..."
          )
          due_now = process_due_scheduled_reminders()
          for d_msg in due_now:
            st.success(d_msg)
        else:
          st.success(
              f"Scheduled '{clean_title}' for {date_str} at {time_str} IST."
              " Emails to the teacher and students will go out once that IST"
              " date and time arrives."
          )
        st.rerun()

  with st.container(border=True):
    st.subheader("Scheduled & Dispatched Reminders")
    reminders_list = st.session_state.get("scheduled_reminders", [])
    if not reminders_list:
      st.info("No reminders scheduled yet.")
    else:
      for idx_r, r_item in enumerate(list(reminders_list)):
        if not isinstance(r_item, dict):
          continue
        r_scope = str(r_item.get("scope_mode", "Specific Class(es)"))
        r_cids = r_item.get("class_ids") or []
        r_cnames = [
            classes_map[c]["name"] for c in r_cids if c in classes_map
        ]
        scope_desc = (
            "Total Classes (" + ", ".join(r_cnames) + ")"
            if r_scope == "Total Classes (All Classes)"
            else (", ".join(r_cnames) if r_cnames else "Selected Class(es)")
        )
        r_status = str(r_item.get("status", "Scheduled"))
        r_dt_str = (
            f"{r_item.get('reminder_date', '')}"
            f" {r_item.get('reminder_time', '')} IST"
        )

        with st.container(border=True):
          rc1, rc2, rc3 = st.columns([2.6, 1.0, 0.8], vertical_alignment="center")
          with rc1:
            st.markdown(
                f"**{r_item.get('title', 'Reminder')}** • `{r_status}`"
            )
            st.caption(
                f"When: **{r_dt_str}** • Scope: **{scope_desc}**"
                + (
                    f" • Sent: {r_item.get('sent_at')}"
                    if r_item.get("sent_at")
                    else ""
                )
            )
            if r_item.get("last_result"):
              st.caption(f"Result: {r_item.get('last_result')}")
          with rc2:
            if st.button(
                "Send Now",
                key=f"rem_send_now_{r_item.get('id', idx_r)}",
                use_container_width=True,
            ):
              ok, fail, t_ok, errs = execute_reminder_dispatch(
                  r_item, trigger_reason="Manual Send Now"
              )
              r_item["status"] = "Sent"
              r_item["sent_at"] = ist_now().strftime("%Y-%m-%d %H:%M IST")
              r_item["last_result"] = (
                  f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students"
                  f" Sent: {ok}, Failed: {fail}"
              )
              save_persistent_data()
              st.success(
                  f"Dispatched '{r_item.get('title')}': Teacher Notified="
                  f"{t_ok}, Student Emails Sent={ok}, Failed={fail}."
              )
              for e in errs[:5]:
                st.error(e)
              st.rerun()
          with rc3:
            if st.button(
                "Delete",
                key=f"rem_del_{r_item.get('id', idx_r)}",
                use_container_width=True,
            ):
              st.session_state.scheduled_reminders.pop(idx_r)
              save_persistent_data()
              st.rerun()

# ------------------------------------------
# SLOT 04: SUBJECT PERFORMANCE & DEFAULTERS
# ------------------------------------------
elif st.session_state.current_view == "slot_7":
  render_quick_class_switcher(active_cls, key_prefix="slot7")

  raw_subjects = active_cls.get("subjects") or []
  subject_options: list[str] = []
  for def_c in DEFAULT_OVERALL_BREAKDOWN_COLS:
    ns = normalize_subject_name(def_c)
    if ns and ns.lower() not in {x.lower() for x in subject_options}:
      subject_options.append(ns)
  for s_raw in raw_subjects:
    ns = normalize_subject_name(s_raw)
    if ns and ns.lower() not in {x.lower() for x in subject_options}:
      subject_options.append(ns)
  active_cls["subjects"] = list(subject_options)

  cur_sel_subj = normalize_subject_name(
      st.session_state.get("slot7_selected_subject", "")
  )
  if not cur_sel_subj or cur_sel_subj.lower() not in {
      x.lower() for x in subject_options
  }:
    cur_sel_subj = subject_options[0] if subject_options else "Overall TUT Att."
    st.session_state.slot7_selected_subject = cur_sel_subj
  else:
    cur_sel_subj = next(
        x for x in subject_options if x.lower() == cur_sel_subj.lower()
    )
    st.session_state.slot7_selected_subject = cur_sel_subj

  with st.container(border=True):
    st.subheader(
        f"Subject Icons & Defaulters — {active_cls['name']}"
    )
    st.caption(
        "Click any **Subject Icon / Button** below (including default"
        " `Overall TUT Att.`, `Overall TH Att.`, and `Overall PR Att.`) to"
        " immediately view that subject's defaulters."
    )

    if subject_options:
      per_row = min(4, len(subject_options))
      for start_idx in range(0, len(subject_options), per_row):
        row_subjs = subject_options[start_idx : start_idx + per_row]
        icon_cols = st.columns(per_row, gap="small")
        for c_i, subj_lbl in enumerate(row_subjs):
          is_sel = subj_lbl.lower() == cur_sel_subj.lower()
          s_df_tmp = compute_subject_summary(
              class_students, subj_lbl, threshold=class_threshold
          )
          s_def_cnt = (
              int((s_df_tmp["status"] == "Defaulter").sum())
              if not s_df_tmp.empty
              else 0
          )
          with icon_cols[c_i]:
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;gap:0.55rem;margin-bottom:0.35rem;">
                    <div class="slot-guide-circle" style="width:44px;height:44px;min-width:44px;font-size:0.58rem;{'background:#0f766e;color:#ffffff;border-color:#0f172a;' if is_sel else ''}">
                        {format_circle_badge_text(subj_lbl)}
                    </div>
                    <div style="font-size:0.78rem;font-weight:700;color:#0f172a;">
                        Defaulters: {s_def_cnt}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button(
                f"{subj_lbl} ({s_def_cnt})",
                key=f"slot7_subj_icon_btn_{active_cls['id']}_{start_idx}_{c_i}",
                type="primary" if is_sel else "secondary",
                use_container_width=True,
            ):
              st.session_state.slot7_selected_subject = subj_lbl
              st.rerun()

    st.divider()
    add_c1, add_c2, add_c3 = st.columns(
        [1.8, 1.0, 1.2], vertical_alignment="bottom"
    )
    with add_c1:
      new_subj_in = st.text_input(
          "Add Subject Column",
          placeholder="e.g., Data Structures, Lab 2",
          key=f"slot7_new_subj_input_{active_cls['id']}",
      )
    with add_c2:
      if st.button(
          "Add Subject",
          type="primary",
          key=f"slot7_add_subj_btn_{active_cls['id']}",
          use_container_width=True,
      ):
        ok_a, msg_a = add_subject_to_class(active_cls, new_subj_in)
        if ok_a:
          st.session_state.slot7_selected_subject = normalize_subject_name(
              new_subj_in
          )
          save_persistent_data()
          st.success(msg_a)
          st.rerun()
        else:
          st.warning(msg_a)
    with add_c3:
      del_target = st.selectbox(
          "Delete Subject",
          options=[""] + subject_options,
          key=f"slot7_del_subj_select_{active_cls['id']}",
      )
      if del_target and st.button(
          f"Delete '{del_target}'",
          key=f"slot7_del_subj_btn_{active_cls['id']}",
          use_container_width=True,
      ):
        ok_d, msg_d = delete_subject_from_class(active_cls, del_target)
        if ok_d:
          if st.session_state.slot7_selected_subject.lower() == del_target.lower():
            st.session_state.slot7_selected_subject = (
                active_cls["subjects"][0]
                if active_cls.get("subjects")
                else "Overall TUT Att."
            )
          save_persistent_data()
          st.success(msg_d)
          st.rerun()
        else:
          st.warning(msg_d)

  subj_summary_df = compute_subject_summary(
      class_students, cur_sel_subj, threshold=class_threshold
  )
  subj_defaulters_df = (
      subj_summary_df[subj_summary_df["status"] == "Defaulter"].copy()
      if not subj_summary_df.empty
      else pd.DataFrame()
  )

  with st.container(border=True):
    st.subheader(
        f"Defaulters for {cur_sel_subj} (< {class_threshold}%) —"
        f" {active_cls['name']}"
    )
    st.caption(
        f"Showing students below **{class_threshold}%** in"
        f" **{cur_sel_subj}** immediately upon selection."
    )

    if subj_defaulters_df.empty:
      st.success(
          f"No defaulters below {class_threshold}% in **{cur_sel_subj}**"
          f" for {active_cls['name']}."
      )
    else:
      st.dataframe(
          subj_defaulters_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "parent_email",
                  "present_units",
                  "total_units",
                  "attendance",
                  "shortfall",
                  "recovery_classes",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "present_units": st.column_config.NumberColumn(
                  "Present", format="%.1f"
              ),
              "total_units": st.column_config.NumberColumn(
                  "Total", format="%.1f"
              ),
              "attendance": st.column_config.NumberColumn(
                  f"{cur_sel_subj} %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "recovery_classes": st.column_config.NumberColumn(
                  "Est. Classes Needed", format="%d"
              ),
          },
      )

      inc_par_s7 = st.checkbox(
          "Also send Parent Alert ('Dear Parent of {name}') alongside Student"
          " Alert ('Dear {name}')",
          value=bool(st.session_state.get("slot7_include_parent_alert", True)),
          key=f"slot7_inc_parent_chk_{active_cls['id']}",
      )
      if inc_par_s7 != st.session_state.slot7_include_parent_alert:
        st.session_state.slot7_include_parent_alert = inc_par_s7
        save_persistent_data()

      s7_ss = st.text_input(
          "Subject Student Alert Subject",
          value=st.session_state.subject_student_subject_template,
          key=f"slot7_ss_{active_cls['id']}",
      )
      s7_sb = st.text_area(
          "Subject Student Alert Body",
          value=st.session_state.subject_student_body_template,
          height=115,
          key=f"slot7_sb_{active_cls['id']}",
      )
      s7_ps = st.text_input(
          "Subject Parent Alert Subject",
          value=st.session_state.subject_parent_subject_template,
          key=f"slot7_ps_{active_cls['id']}",
          disabled=not inc_par_s7,
      )
      s7_pb = st.text_area(
          "Subject Parent Alert Body",
          value=st.session_state.subject_parent_body_template,
          height=115,
          key=f"slot7_pb_{active_cls['id']}",
          disabled=not inc_par_s7,
      )

      sa1, sa2 = st.columns(2)
      with sa1:
        if st.button(
            "Save Subject Alert Templates",
            key=f"slot7_save_tpl_{active_cls['id']}",
            use_container_width=True,
        ):
          st.session_state.subject_student_subject_template = s7_ss
          st.session_state.subject_student_body_template = s7_sb
          st.session_state.subject_parent_subject_template = s7_ps
          st.session_state.subject_parent_body_template = s7_pb
          save_persistent_data()
          st.success("Subject alert templates saved!")
      with sa2:
        if st.button(
            f"Send {cur_sel_subj} Alerts to {len(subj_defaulters_df)}"
            " Defaulter(s)",
            type="primary",
            key=f"slot7_send_alerts_{active_cls['id']}",
            use_container_width=True,
        ):
          st.session_state.subject_student_subject_template = s7_ss
          st.session_state.subject_student_body_template = s7_sb
          st.session_state.subject_parent_subject_template = s7_ps
          st.session_state.subject_parent_body_template = s7_pb
          with st.spinner(
              f"Sending {cur_sel_subj} low-attendance alerts..."
          ):
            ok, fail, send_errs = dispatch_subject_defaulter_emails(
                defaulters_df=subj_defaulters_df,
                subject_name=cur_sel_subj,
                class_obj=active_cls,
                include_parent=bool(inc_par_s7),
                student_subj_tpl=s7_ss,
                student_body_tpl=s7_sb,
                parent_subj_tpl=s7_ps,
                parent_body_tpl=s7_pb,
            )
          st.success(f"Sent {ok} subject alert email(s), {fail} failed.")
          for e in send_errs[:5]:
            st.error(e)

  with st.container(border=True):
    st.subheader(f"All Students in {cur_sel_subj} — {active_cls['name']}")
    if not subj_summary_df.empty:
      st.dataframe(
          subj_summary_df[
              [
                  "roll_no",
                  "name",
                  "present_units",
                  "total_units",
                  "attendance",
                  "shortfall",
                  "recovery_classes",
                  "status",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "present_units": st.column_config.NumberColumn(
                  "Present", format="%.1f"
              ),
              "total_units": st.column_config.NumberColumn(
                  "Total", format="%.1f"
              ),
              "attendance": st.column_config.NumberColumn(
                  f"{cur_sel_subj} %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "recovery_classes": st.column_config.NumberColumn(
                  "Est. Classes Needed", format="%d"
              ),
              "status": "Status",
          },
      )
    else:
      st.info("No students in this class yet.")

# ------------------------------------------
# SLOT 05: TRACE EMAILS
# ------------------------------------------
elif st.session_state.current_view == "slot_4":
  render_quick_class_switcher(active_cls, key_prefix="slot4")
  with st.container(border=True):
    st.subheader("Email Dispatch Trace Log")
    history = st.session_state.dispatch_history
    if not history:
      st.info(
          "No emails have been dispatched yet. Attendance alerts, personal"
          " notifications, and scheduled reminders will appear here."
      )
    else:
      hist_df = pd.DataFrame(history)
      all_classes_in_log = (
          ["All Classes"]
          + sorted(
              hist_df["class_name"].dropna().unique().tolist()
              if "class_name" in hist_df.columns
              else []
          )
      )
      all_types_in_log = (
          ["All Types"]
          + sorted(
              hist_df["mail_type"].dropna().unique().tolist()
              if "mail_type" in hist_df.columns
              else []
          )
      )

      f_c1, f_c2 = st.columns(2)
      with f_c1:
        default_cls_idx = (
            all_classes_in_log.index(active_cls["name"])
            if active_cls["name"] in all_classes_in_log
            else 0
        )
        cls_filter = st.selectbox(
            "Filter by Class",
            options=all_classes_in_log,
            index=default_cls_idx,
            key="trace_class_filter",
        )
      with f_c2:
        type_filter = st.selectbox(
            "Filter by Email Type",
            options=all_types_in_log,
            key="trace_type_filter",
        )

      view_df = hist_df.copy()
      if cls_filter != "All Classes" and "class_name" in view_df.columns:
        view_df = view_df[view_df["class_name"] == cls_filter]
      if type_filter != "All Types" and "mail_type" in view_df.columns:
        view_df = view_df[view_df["mail_type"] == type_filter]

      st.dataframe(view_df, use_container_width=True, hide_index=True)

      c_exp, c_clr = st.columns(2)
      with c_exp:
        st.download_button(
            "Download Trace Log CSV",
            data=view_df.to_csv(index=False).encode("utf-8"),
            file_name=f"email_trace_log_{ist_today()}.csv",
            mime="text/csv",
            use_container_width=True,
        )
      with c_clr:
        if st.button(
            "Clear Trace History",
            key="clear_trace_btn",
            use_container_width=True,
        ):
          st.session_state.dispatch_history = []
          save_persistent_data()
          st.rerun()

# ------------------------------------------
# SLOT 06: ADDING STUDENT INFO
# ------------------------------------------
elif st.session_state.current_view == "slot_5":
  render_quick_class_switcher(active_cls, key_prefix="slot5")
  with st.container(border=True):
    st.subheader(f"Add Student Info to {active_cls['name']}")
    with st.form(
        f"add_student_form_{active_cls['id']}", clear_on_submit=True
    ):
      f1, f2 = st.columns(2)
      with f1:
        s_roll = st.text_input("Roll No", placeholder="e.g., 103")
        s_name = st.text_input("Student Name", placeholder="e.g., Rohan Verma")
        s_phone = st.text_input(
            "Student / Parent Phone (Optional for SMS/WhatsApp)",
            placeholder="+919876543210",
        )
      with f2:
        s_email = st.text_input(
            "Student Email", placeholder="rohan.student@example.com"
        )
        s_parent_email = st.text_input(
            "Parent Email", placeholder="rohan.parent@example.com"
        )

      if st.form_submit_button("Add Student Info", type="primary"):
        if not s_name.strip():
          st.warning("Please enter a student name.")
        else:
          clean_roll = (
              s_roll.strip() or str(len(class_students) + 101)
          )
          clean_phone = normalize_phone_e164(s_phone) if s_phone.strip() else ""
          class_students.append(
              sanitize_student_record(
                  {
                      "roll_no": clean_roll,
                      "name": s_name.strip(),
                      "email": s_email.strip(),
                      "parent_email": s_parent_email.strip(),
                      "phone": clean_phone,
                      "present_units": 0.0,
                      "total_units": 0.0,
                      "attendance_pct": 0.0,
                      "has_attendance": False,
                      "subjects": {},
                  },
                  clean_roll,
              )
          )
          active_cls["students"] = class_students
          save_persistent_data()
          st.session_state.last_banner_msg = (
              f"Added {s_name.strip()} (Roll {clean_roll}) to"
              f" {active_cls['name']}."
          )
          st.rerun()

  with st.container(border=True):
    st.subheader(
        f"Bulk Import Student Info (.csv / .xlsx) — {active_cls['name']}"
    )
    st.caption(
        "Expected columns: `roll_no`, `name`, `email`, `parent_email`, and"
        " optional `phone`."
    )
    roster_file = st.file_uploader(
        "Upload Student Info File",
        type=["csv", "xlsx"],
        key=f"roster_upload_{active_cls['id']}",
    )
    roster_mode = st.radio(
        "Import Mode",
        options=[
            "Merge by Roll No (Update existing & add new)",
            "Replace class student list",
        ],
        horizontal=True,
        key=f"roster_import_mode_{active_cls['id']}",
    )
    if roster_file is not None:
      try:
        xl_sheets = (
            pd.ExcelFile(roster_file).sheet_names
            if roster_file.name.lower().endswith(".xlsx")
            else [None]
        )
        chosen_sheet = (
            st.selectbox(
                "Select Worksheet",
                options=xl_sheets,
                key=f"roster_sheet_{active_cls['id']}",
            )
            if xl_sheets != [None]
            else None
        )
        rdf = load_spreadsheet_dataframe(roster_file, sheet_name=chosen_sheet)
        st.dataframe(rdf.head(10), use_container_width=True, hide_index=True)

        if st.button(
            "Import Student Info",
            type="primary",
            key=f"import_roster_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          imported_list = []
          for idx, row in rdf.iterrows():
            r_name = str(
                row.get("name")
                or row.get("student_name")
                or row.get("student name")
                or ""
            ).strip()
            r_roll = str(
                row.get("roll_no")
                or row.get("roll no")
                or row.get("roll")
                or (idx + 101)
            ).strip()
            r_email = str(
                row.get("email") or row.get("student_email") or ""
            ).strip()
            r_parent = str(
                row.get("parent_email") or row.get("parent email") or ""
            ).strip()
            r_phone = str(
                row.get("phone") or row.get("mobile") or row.get("contact") or ""
            ).strip()
            if r_name or r_email or r_parent:
              imported_list.append(
                  sanitize_student_record(
                      {
                          "roll_no": r_roll,
                          "name": r_name or f"Student {r_roll}",
                          "email": r_email,
                          "parent_email": r_parent,
                          "phone": r_phone,
                          "present_units": 0.0,
                          "total_units": 0.0,
                          "attendance_pct": 0.0,
                          "has_attendance": False,
                          "subjects": {},
                      },
                      r_roll,
                  )
              )

          if not imported_list:
            st.warning("No valid student rows found in the uploaded file.")
          else:
            if roster_mode.startswith("Replace"):
              active_cls["students"] = imported_list
            else:
              existing_map = {
                  str(s.get("roll_no", "")).strip().lower(): s
                  for s in class_students
              }
              for item in imported_list:
                key_r = item["roll_no"].strip().lower()
                if key_r in existing_map:
                  existing_map[key_r]["name"] = (
                      item["name"] or existing_map[key_r]["name"]
                  )
                  existing_map[key_r]["email"] = (
                      item["email"] or existing_map[key_r]["email"]
                  )
                  existing_map[key_r]["parent_email"] = (
                      item["parent_email"]
                      or existing_map[key_r]["parent_email"]
                  )
                  existing_map[key_r]["phone"] = (
                      item["phone"] or existing_map[key_r].get("phone", "")
                  )
                else:
                  class_students.append(item)
              active_cls["students"] = class_students

            save_persistent_data()
            st.session_state.last_banner_msg = (
                f"Imported {len(imported_list)} student record(s) into"
                f" {active_cls['name']}."
            )
            st.rerun()
      except Exception as exc:
        st.error(f"Could not read file: {exc}")

  with st.container(border=True):
    st.subheader(
        f"Edit Student Contact Info — {active_cls['name']}"
    )
    st.caption(
        "Update names, emails, or phone numbers here. Calculated overall"
        " attendance % is protected and shown as read-only."
    )
    if class_students:
      edit_df = pd.DataFrame([
          {
              "roll_no": str(s.get("roll_no", "")),
              "name": str(s.get("name", "")),
              "email": str(s.get("email", "")),
              "parent_email": str(s.get("parent_email", "")),
              "phone": str(s.get("phone", "") or ""),
              "attendance_pct": (
                  float(s.get("attendance_pct", 0.0))
                  if s.get("has_attendance")
                  else 0.0
              ),
          }
          for s in class_students
      ])
      edited_df = st.data_editor(
          edit_df,
          use_container_width=True,
          hide_index=True,
          num_rows="dynamic",
          disabled=["attendance_pct"],
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "phone": "Phone (+CC)",
              "attendance_pct": st.column_config.NumberColumn(
                  "Overall % (Locked)", format="%.1f%%"
              ),
          },
          key=f"student_roster_editor_{active_cls['id']}",
      )
      if st.button(
          "Save Student Info Changes",
          type="primary",
          key=f"save_roster_edits_btn_{active_cls['id']}",
          use_container_width=True,
      ):
        old_by_roll = {
            str(s.get("roll_no", "")).strip().lower(): s
            for s in class_students
        }
        updated_students = []
        for idx, r in edited_df.iterrows():
          r_roll = str(r.get("roll_no", "")).strip() or str(idx + 101)
          r_name = str(r.get("name", "")).strip()
          if not r_name and not r_roll:
            continue
          prev_s = old_by_roll.get(r_roll.lower(), {})
          updated_students.append(
              sanitize_student_record(
                  {
                      "roll_no": r_roll,
                      "name": r_name or f"Student {r_roll}",
                      "email": str(r.get("email", "")).strip(),
                      "parent_email": str(r.get("parent_email", "")).strip(),
                      "phone": str(r.get("phone", "") or "").strip(),
                      "present_units": prev_s.get("present_units", 0.0),
                      "total_units": prev_s.get("total_units", 0.0),
                      "attendance_pct": prev_s.get("attendance_pct", 0.0),
                      "has_attendance": prev_s.get("has_attendance", False),
                      "subjects": prev_s.get("subjects", {}),
                  },
                  r_roll,
              )
          )
        active_cls["students"] = updated_students
        save_persistent_data()
        st.session_state.last_banner_msg = (
            f"Saved {len(updated_students)} student record(s) for"
            f" {active_cls['name']}."
        )
        st.rerun()
    else:
      st.info("No student records yet.")

# ------------------------------------------
# SLOT 07: DEFAULTER LIST
# ------------------------------------------
elif st.session_state.current_view == "slot_3":
  render_quick_class_switcher(active_cls, key_prefix="slot3")
  with st.container(border=True):
    st.subheader(
        f"Defaulters (< {class_threshold}%) — {active_cls['name']}"
    )
    if defaulters_df.empty:
      st.success(
          f"No defaulters below {class_threshold}% in {active_cls['name']}."
      )
    else:
      st.dataframe(
          defaulters_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "parent_email",
                  "attendance",
                  "shortfall",
                  "recovery_classes",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "attendance": st.column_config.NumberColumn(
                  "Overall %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "recovery_classes": st.column_config.NumberColumn(
                  "Est. Classes Needed", format="%d"
              ),
          },
      )

      d_c1, d_c2 = st.columns(2)
      with d_c1:
        st.download_button(
            "Download Defaulters CSV",
            data=defaulters_df.to_csv(index=False).encode("utf-8"),
            file_name=(
                f"defaulters_{active_cls['id']}_below_{class_threshold}pct_{ist_today()}.csv"
            ),
            mime="text/csv",
            use_container_width=True,
        )
      with d_c2:
        if st.button(
            f"Send Alert to All {len(defaulters_df)} Defaulter(s)",
            type="primary",
            key=f"slot3_send_all_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          with st.spinner("Sending separate Student & Parent alert emails..."):
            ok, fail, send_errs = dispatch_defaulter_emails(
                defaulters_df,
                trigger_label="Defaulter List Bulk Alert",
                class_obj=active_cls,
            )
          st.success(f"Sent {ok} alert email(s), {fail} failed.")
          for s_err in send_errs[:5]:
            st.error(s_err)
