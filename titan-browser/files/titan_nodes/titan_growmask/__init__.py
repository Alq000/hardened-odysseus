"""GrowMaskWithBlur, copied from kijai/ComfyUI-KJNodes (GPL-3.0) nodes/mask_nodes.py at commit
ab72eda7ffad6280422d71ab7d54d3fb87c0ba18, so titan does not have to load the whole KJNodes pack (openjutsu's swap
workflows use only this node from it). Same name, inputs, outputs and arithmetic; only the progress bar is gone."""
import numpy as np
import scipy.ndimage
import torch
from PIL import Image, ImageFilter

from comfy import model_management
from nodes import MAX_RESOLUTION

main_device = model_management.get_torch_device()


def tensor2pil(image):
    return [Image.fromarray(np.clip(255. * image.cpu().numpy().squeeze(), 0, 255).astype(np.uint8))]


def pil2tensor(image):
    return torch.from_numpy(np.array(image).astype(np.float32) / 255.0).unsqueeze(0)


class GrowMaskWithBlur:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mask": ("MASK",),
                "expand": ("INT", {"default": 0, "min": -MAX_RESOLUTION, "max": MAX_RESOLUTION, "step": 1}),
                "incremental_expandrate": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100.0, "step": 0.1}),
                "tapered_corners": ("BOOLEAN", {"default": True}),
                "flip_input": ("BOOLEAN", {"default": False}),
                "blur_radius": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100, "step": 0.1}),
                "lerp_alpha": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01}),
                "decay_factor": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            },
            "optional": {
                "fill_holes": ("BOOLEAN", {"default": False}),
            },
        }

    CATEGORY = "KJNodes/masking"
    RETURN_TYPES = ("MASK", "MASK",)
    RETURN_NAMES = ("mask", "mask_inverted",)
    FUNCTION = "expand_mask"

    def expand_mask(self, mask, expand, tapered_corners, flip_input, blur_radius, incremental_expandrate, lerp_alpha,
                    decay_factor, fill_holes=False):
        import kornia.morphology as morph
        alpha = lerp_alpha
        decay = decay_factor
        if flip_input:
            mask = 1.0 - mask
        growmask = mask.reshape((-1, mask.shape[-2], mask.shape[-1]))
        out = []
        previous_output = None
        current_expand = expand
        for m in growmask:
            output = m.unsqueeze(0).unsqueeze(0).to(main_device)
            if abs(round(current_expand)) > 0 and output.max() > 0:
                if tapered_corners:
                    kernel = torch.tensor([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=torch.float32, device=output.device)
                else:
                    kernel = torch.tensor([[1, 1, 1], [1, 1, 1], [1, 1, 1]], dtype=torch.float32, device=output.device)
                for _ in range(abs(round(current_expand))):
                    if current_expand < 0:
                        output = morph.erosion(output, kernel)
                    else:
                        output = morph.dilation(output, kernel)
            output = output.squeeze(0).squeeze(0)
            if current_expand < 0:
                current_expand -= abs(incremental_expandrate)
            else:
                current_expand += abs(incremental_expandrate)
            if fill_holes:
                binary_mask = output > 0
                filled = scipy.ndimage.binary_fill_holes(binary_mask.cpu().numpy())
                output = torch.from_numpy(filled.astype(np.float32)).to(output.device)
            if alpha < 1.0 and previous_output is not None:
                output = alpha * output + (1 - alpha) * previous_output
            if decay < 1.0 and previous_output is not None:
                output += decay * previous_output
                output = output / output.max()
            previous_output = output
            out.append(output.cpu())
        if blur_radius != 0:
            for idx, tensor in enumerate(out):
                pil_image = tensor2pil(tensor.cpu().detach())[0]
                pil_image = pil_image.filter(ImageFilter.GaussianBlur(blur_radius))
                out[idx] = pil2tensor(pil_image)
            blurred = torch.cat(out, dim=0)
            return (blurred, 1.0 - blurred)
        return (torch.stack(out, dim=0), 1.0 - torch.stack(out, dim=0),)


NODE_CLASS_MAPPINGS = {"GrowMaskWithBlur": GrowMaskWithBlur}
NODE_DISPLAY_NAME_MAPPINGS = {"GrowMaskWithBlur": "Grow Mask With Blur"}
