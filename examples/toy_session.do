* Synthetic demo data only. Run with run_code in an explicit session,
* or with run_file in session mode on an existing session_id.
clear
set obs 5
generate int id = _n
generate double treated = mod(id, 2)
generate double income = 100 + 10 * id
generate double score = 50 + 2 * treated + 0.25 * income
display "SWM_TOY_SESSION rows=" _N
quietly summarize score
display "SWM_TOY_SESSION score_mean=" %8.2f r(mean)
save "swm_session_toy.dta", replace
