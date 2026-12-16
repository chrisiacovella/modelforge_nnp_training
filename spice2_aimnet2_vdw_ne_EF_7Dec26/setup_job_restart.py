import toml
import os
from pathlib import Path
import wandb
from jinja2 import Environment, FileSystemLoader, Template


restart_prefix = "r1"
input_prefix = "config"
# read in the toml file and extract the parameters for wandb logging
# to not have to think about it, have it just look for all .toml files in the directory
directory = Path("./")



# looking at using per atom force in early stopping instead of per system energy.
# This uses a single ASE value
def render_file(
    environment: Environment, template_path: str, data: dict, add_quotes: bool = True
) -> str:
    template = environment.get_template(template_path)
    # we want strings to be rendered with quotes around them
    # so we will preprocess the data dictionary
    if add_quotes:
        for key, value in data.items():
            if isinstance(value, str):
                data[key] = f'"{value}"'
    # convert any bool to lowercase for the .toml file
    for key, value in data.items():
        if isinstance(value, bool):
            data[key] = str(value).lower()

    return template.render(data)



# Match all .toml files in the directory
toml_files = [f for f in directory.glob(f"{input_prefix}*.toml") if f.is_file()]
# match to only those that start with the specified prefix
print(toml_files)

# read in the toml file and grab some data
wandb_group = "modelforge_nnps"


projects_aggregation = {}
projects = []
for file in toml_files:
    with open(file, "r") as f:

        data = toml.load(f)
        project = data["training"]["experiment_logger"]["wandb_configuration"]["project"]
        experiment_name = data["runtime"]["experiment_name"]
        projects_aggregation[experiment_name] = {"project": project, "file": str(file)}
        if project not in projects:
            projects.append(project)

wb = wandb.Api()

# we need to figure out the run.id from wandb
for project in projects:
    runs = wb.runs(f"{wandb_group}/{project}")

    # Extract a list of all 8-character run IDs
    for run in runs:
        run_id = run.id
        run_name = run.name
        print(run.id)
        print(run.name)
        projects_aggregation[run.name]['id'] = run.id

slurm_file_names = []
# we need to now open up each toml file and rewrite some information, saving to a restart.
for experiment_name in projects_aggregation.keys():
    file = projects_aggregation[experiment_name]["file"]
    run_id = projects_aggregation[experiment_name]["id"]
    project = projects_aggregation[experiment_name]['project']
    with open(file, "r") as f:
        data = toml.load(f)
        save_dir = data["training"]["experiment_logger"]["wandb_configuration"]["save_dir"]
        data["training"]["experiment_logger"]["wandb_configuration"]["run_id"] = run_id
        data["runtime"]["checkpoint_path"] = f"{save_dir}/{project}/{run_id}/checkpoints/last.ckpt"

        output_file = f"{restart_prefix}_{file}"
        with open(output_file, "w") as f_out:
            toml.dump(data, f_out)

        env = Environment(loader=FileSystemLoader("jinja_templates"))
        slurm_template = "slurm_job.jinja"

        python_cmd = (
            f"python /data1/choderaj/iacovec/modelforge/scripts/perform_training.py "
            f"--condensed_config_path {output_file} "
            f"--accelerator 'gpu' --device [0]"
        )
        #

        slurm_script = render_file(
            env,
            slurm_template,
            {
                "job_name": f"{restart_prefix}_{experiment_name}",
                "python_cmd": python_cmd,
            },
            add_quotes=False,
        )
        submit_slurm = f"{restart_prefix}_submit_slurm_{run_id}.sh"
        slurm_file_names.append(submit_slurm)

        with open(submit_slurm, "w+") as f:
            f.write(slurm_script)


# create a single script to submit all the slurm jobs
with open(f"{restart_prefix}_submit_all_slurm_jobs.sh", "w") as f:
    f.write("#!/bin/bash\n\n")
    for file_name in slurm_file_names:
        f.write(f"sbatch {file_name}\n")