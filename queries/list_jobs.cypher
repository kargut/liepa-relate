// Question: Which jobs does the shop have a materials list for?
//
// Parameters: none
//
// Customer query: it reads the public side only.
//
// One row per job. job_id is what materials_for_job takes. size_unit is the
// unit of the size that job is measured in, such as m2. It is null for a job
// that needs the same materials every time, such as resealing one bathtub.
// description_en says what the job covers and what its size measures.

MATCH (j:Job)
RETURN j.id AS job_id,
       j.name_lv AS name_lv,
       j.name_en AS name_en,
       j.size_unit AS size_unit,
       j.description_en AS description_en
ORDER BY job_id
