* Synthetic demo data only. Self-contained: run with run_file in batch mode.
* The batch runtime does not inherit any open session's data or working directory.
clear
set obs 5
generate int id = _n
generate double treated = mod(id, 2)
generate double income = 100 + 10 * id
generate double score = 50 + 2 * treated + 0.25 * income
display "SWM_TOY_BATCH rows=" _N
quietly summarize score
display "SWM_TOY_BATCH score_mean=" %8.2f r(mean)
save "swm_batch_toy.dta", replace
