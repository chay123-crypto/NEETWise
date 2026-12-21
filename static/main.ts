declare const marked:any
export {}
function changeMode(mode) {
    const form=document.getElementById('mainForm') as HTMLFormElement
    const textInput=document.getElementById('ques') as HTMLInputElement
    const label=document.getElementById('questionLabel')
    const textArea=document.getElementById('textArea') as HTMLInputElement
    const langSection=document.getElementById('langSection')
    const modeSection=document.getElementById('modeSection')
    const text=document.getElementById('answerText')
    const source=document.querySelector<HTMLElement>('[name="sources"]')
    textInput.value=''   
    textArea.value='' 
    source.innerHTML=''
    text.innerHTML=''
    if (mode=='Explain') {
        form.action='/explain'
        label.textContent="Question"
        textInput.style.display='block'
        textArea.style.display='none'
        langSection.style.display='block'
        modeSection.style.display='block'
        source.style.display='block'
    } else {
        form.action='/misconception'
        label.textContent="Your Understanding"
        textInput.style.display='none'
        textArea.style.display='block'
        langSection.style.display='none'
        modeSection.style.display='none'
        source.style.display='none'
    }
}
changeMode('Explain');
let messageId=null;
let feedbackMessageTimer=null;

document.getElementById('mainForm').addEventListener('submit',function(e)
{
    e.preventDefault()
    const form=new FormData(this as HTMLFormElement)
    messageId=null
    document.getElementById('answerFeedback').style.display='none'
    const feedbackStatus=document.getElementById('feedbackStatus')
    clearTimeout(feedbackMessageTimer)
    feedbackStatus.textContent=''
    feedbackStatus.style.opacity='1'
    document.querySelectorAll<HTMLButtonElement>('#answerFeedback button').forEach(b=>{b.disabled=false})
    document.getElementById('answerText').innerHTML=''
    document.querySelector('[name="sources"]').innerHTML=''
    const loader=document.getElementById('loader') 
    loader.style.display='block' 
    let buffer=''
    
    if((document.getElementById('mainForm') as HTMLFormElement).action.includes('/explain'))
    {
        fetch('/explain',{method :'POST',body: form}).then(
            res=>{
                if(res.status===400) 
                {
                res.json().then(data=>{
                    document.getElementById('answerText').innerHTML=data.error
                    document.querySelector('[name="sources"]').innerHTML="NIL"
                    document.getElementById('loader').style.display='none'
                })
                    return
                }
                const reader=res.body.getReader()
                const decoder=new TextDecoder()
                function read()
                {
                    reader.read().then(({done,value})=>{
                        if(done)
                        {
                            return
                        }
                        const chunk=decoder.decode(value)
                        const lines=chunk.split('\n\n').filter(l=>l!="")
                        for(const line of lines)
                        {
                            const raw=line.replace(/^data:\s*/,'').trim()
                            if(raw=='[DONE]')
                            {
                                loader.style.display='none'
                                const box=document.getElementById('answerText')
                                if(!buffer.trim()){
                                    box.textContent='The server returned an empty answer. Check the Flask terminal for errors.'
                                    return
                                }
                                box.innerHTML=marked.parse(buffer).replace(/\n/g, '<br>')
                                if(messageId){document.getElementById('answerFeedback').style.display='block'}
                                return
                            }
                        const data=JSON.parse(raw)
                        if(data.message_id) messageId=data.message_id
                        if(data.token)
                        {
                            loader.style.display = 'none' 
                            const answerbox=document.getElementById('answerText')
                            buffer+=data.token
                            answerbox.innerHTML=buffer.replace(/\n/g, '<br>')
                        }
                        if(data.citations)
                        {
                            const sourcebox=document.querySelector('[name="sources"]')
                            for(const[ch,page] of data.citations)
                            {
                                sourcebox.innerHTML+=('<p>NCERT '+ch+' - Page No: '+page+'</p>')
                            }
                        }
                        }
                        read()
                    })
                } 
                read() 
            }  
        )
    }
    else
    {
        fetch('/misconception',{method :'POST',body: form}).then(
            res=>{
                if(res.status===400) 
                {
                res.json().then(data=>{
                    document.getElementById('answerText').innerHTML=data.error
                    document.querySelector('[name="sources"]').innerHTML="NIL"
                    document.getElementById('loader').style.display='none'
                })
                    return
                }
                const reader=res.body.getReader()
                const decoder=new TextDecoder()
                function read()
                {
                    reader.read().then(({done,value})=>{
                        if(done)
                        {
                            return
                        }
                        const chunk=decoder.decode(value)
                        const lines=chunk.split('\n\n').filter(l=>l!="")
                        for(const line of lines)
                        {
                            const raw=line.replace(/^data:\s*/,'').trim()
                            if(raw=='[DONE]')
                        {
                            loader.style.display='none'
                            document.getElementById('answerText').innerHTML=buffer.trim()?marked.parse(buffer):'The server returned an empty answer. Check the Flask terminal for errors.'
                            return
                        }
                        const data=JSON.parse(raw)
                        if(data.token)
                        {
                            loader.style.display = 'none' 
                            const answerbox=document.getElementById('answerText')
                            buffer+=data.token
                            answerbox.innerHTML=buffer
                        }
                        }
                        read()
                    })
                } 
                read() 
            }  
        )
    }  
}) 
document.querySelectorAll<HTMLButtonElement>('#answerFeedback button').forEach(button=>{
    button.addEventListener('click',async()=>{
        if(!messageId) return
        const status=document.getElementById('feedbackStatus')
        clearTimeout(feedbackMessageTimer)
        status.textContent=''
        status.style.opacity='1'
        try{
            const res=await fetch('/feedback',{
                method:'POST',
                headers:{'Content-Type':'application/json'},
                body:JSON.stringify({message_id:messageId,ratings:Number(button.dataset.rating)})
            })
            const result=await res.json()
            if(!res.ok||!result.ok) throw new Error(result.error||'Could not save feedback')
            status.textContent='Thanks for your feedback!'
            feedbackMessageTimer=setTimeout(()=>{
                status.style.opacity='0'
                setTimeout(()=>{
                    status.textContent=''
                    status.style.opacity='1'
                },500)
            },5000)
            document.querySelectorAll<HTMLButtonElement>('#answerFeedback button').forEach(b=>{b.disabled=true})
        }catch(err){
            status.textContent=err.message
        }
    })
})
